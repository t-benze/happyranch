"""In-memory tracker for the active session + subprocess PID per (task_id, agent).

The session_id half gates agent callbacks (409 `unknown_session` if the
caller's session isn't current). The pid half exists so `/tasks/{id}/cancel`
can deliver cancellation to every live subprocess attached to a cancelled
subtree without grepping the process table.

THR-207 task-producer wiring: the opaque **cancel control** half is the
cancellation authority for wired (contained) task sessions. The cancel route
invokes the registered control (which drives the HostSessionSupervisor's
opaque containment handle) instead of signalling the PID directly; the PID is
retained as diagnostic/restart evidence only and is never the cancellation
path for a session that holds a control.

The PID diagnostics and opaque cancel controls are **versioned by
session_id**: a registration can only ever touch its own generation's slot, a
superseded invocation's late registration is rejected (no-op) and its terminal
cleanup is a no-op, and every lookup/iteration resolves the CURRENTLY active
generation's control/PID — cancellation can never invoke an old or
already-terminal token.
"""
from __future__ import annotations

from runtime.infrastructure.org_access_fence import OrgAccessFence


class OrgFenceGuardian:
    """Original interval survives daemon loss until positive native closure.

    The shell inherits the SAME locked open-file description. EOF, parent loss
    and a dead PID never authorize release. The original supervisor alone sends
    the close instruction after its native receipt. No platform transport changes.
    """

    _held: set[OrgFenceGuardian] = set()

    def __init__(self, fence: OrgAccessFence) -> None:
        import subprocess
        fence.assert_held()
        self.root = fence.root
        self.original_owner = None
        script = (
            "printf 'org-access-ready\\n'; "
            "while IFS= read -r closure; do "
            "if [ \"$closure\" = org-access-closed ]; then exit 0; fi; done; "
            "while :; do /bin/sleep 86400; done"
        )
        self.process = subprocess.Popen(
            ['/bin/sh', '-c', script], pass_fds=(fence.fd,),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True, env={},
        )
        # Retain before ANY fallible handshake. A failed handshake is unknown.
        self._held.add(self)
        import selectors
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            if not selector.select(.5) or self.process.stdout.readline() != b'org-access-ready\n':
                from runtime.infrastructure.org_access_fence import OrgAccessHeld
                raise OrgAccessHeld('org_access_guardian_unconfirmed')

    def close_confirmed(self) -> None:
        from runtime.infrastructure.org_access_fence import OrgAccessHeld
        if self.process.poll() is not None:
            raise OrgAccessHeld('org_access_original_guardian_lost')
        self.process.stdin.write(b'org-access-closed\n')
        self.process.stdin.flush()
        self.process.wait(timeout=.5)
        if self.process.returncode != 0:
            raise OrgAccessHeld('org_access_guardian_close_unconfirmed')
        self.process.stdin.close()
        self.process.stdout.close()
        self._held.remove(self)

from collections.abc import Callable
from contextlib import contextmanager
from threading import Lock
from typing import Iterator


class SessionTracker:
    def __init__(self) -> None:
        self._active: dict[tuple[str, str], str] = {}
        # PID diagnostics, versioned by session_id: (task_id, agent) ->
        # {session_id: pid}. A registration can only ever touch its OWN
        # generation's slot — a superseded invocation can never overwrite the
        # newer generation's diagnostic pid.
        self._pids: dict[tuple[str, str], dict[str, int]] = {}
        # Opaque cancellation controls for wired (contained) task sessions
        # (THR-207): (task_id, agent) -> {session_id: callable} that cancels
        # the logical invocation through the HostSessionSupervisor's opaque
        # containment handle. Versioned by session_id like the PID half, so
        # registration is generation-owned. Invoked by the /tasks/{id}/cancel
        # route — which resolves ONLY the currently active generation's
        # control; the PID is never the cancellation authority for a session
        # that holds a control.
        self._cancel_controls: dict[tuple[str, str], dict[str, Callable[[], None]]] = {}
        # Additive: map session_id → (org_slug, task_id, agent_name) for
        # four-part server-authoritative provenance.  Callers that supply an
        # org_slug on set_active() populate this index; callers that don't
        # (legacy, tests) leave it empty and get_by_session still returns
        # only (task_id, agent_name) for backward compatibility.
        self._context_by_session: dict[str, tuple[str, str, str]] = {}
        # Server-owned purpose is scoped to an exact active runtime generation.
        self._recovery_sessions: set[str] = set()
        # A live monotonic recovery budget is deliberately process-local.  Its
        # durable companion is the wall expiry in the recovery ledger; never
        # persist this value across a restart.
        self._recovery_deadlines: dict[str, float] = {}
        self._lock = Lock()
        # Per-(task_id, agent_name) lease map for linearizing session-bound
        # B2 custom-skill creation against clear()/set_active() on the SAME
        # binding. Each key maps to a threading.Lock acquired around B2
        # creation and session mutation. This ensures same-binding mutual
        # exclusion WITHOUT serializing unrelated task/agent pairs through
        # a single SessionTracker-wide mutex.
        #
        # Guarded by self._lock during creation only; the Lock objects
        # themselves provide the per-binding synchronization.
        self._binding_leases: dict[tuple[str, str], Lock] = {}

    @contextmanager
    def _thread_release_observation_guard(self, org_slug, agent_id, selected_sid, budget):
        """Current task bindings only; absence never certifies thread retirement."""
        from runtime.infrastructure.thread_delivery_release import ReleaseUnavailable
        if type(self) is not SessionTracker:
            raise ReleaseUnavailable("tracker_topology_unavailable")
        if not self._lock.acquire(timeout=budget.lock_timeout()):
            raise ReleaseUnavailable("tracker_busy")
        try:
            budget.population(self._active)
            if type(self._context_by_session) is not dict:
                raise ReleaseUnavailable("tracker_context_unavailable")
            records, seen = [], set()
            for key, sid in self._active.items():
                if type(key) is not tuple or len(key) != 2:
                    raise ReleaseUnavailable("tracker_identity_unavailable")
                task, agent = key
                budget.text(task)
                budget.text(agent)
                budget.text(sid)
                context = self._context_by_session.get(sid)
                if type(context) is not tuple or len(context) != 3:
                    raise ReleaseUnavailable("tracker_context_unavailable")
                org, native_task, native_agent = context
                budget.text(org)
                budget.text(native_task)
                budget.text(native_agent)
                if org != org_slug or (native_task, native_agent) != key or sid in seen:
                    raise ReleaseUnavailable("tracker_context_unavailable")
                seen.add(sid)
                if agent == agent_id or sid == selected_sid:
                    raise ReleaseUnavailable("tracker_current_owner")
                records.append((task, agent, sid))
            # Exact indexed lookup only; never copy/iterate historical context.
            if self._context_by_session.get(selected_sid) is not None:
                raise ReleaseUnavailable("tracker_context_unavailable")
            budget.check()
            yield tuple(records)
        finally:
            self._lock.release()

    def _get_binding_lease(self, task_id: str, agent: str) -> Lock:
        """Return the per-binding Lock for (task_id, agent).

        Creates a new Lock if one doesn't exist.  The caller must
        acquire the returned Lock (typically via a context manager).
        The Lock persists in the map; cleanup is not required for
        correctness and the objects are small.
        """
        key = (task_id, agent)
        with self._lock:
            lock = self._binding_leases.get(key)
            if lock is None:
                lock = Lock()
                self._binding_leases[key] = lock
            return lock

    def binding_lease(self, task_id: str, agent: str) -> Lock:
        """Return the binding lease for a short synchronous admission section.

        Route callers may hold this only while they recheck the active
        generation and synchronously enter the database admission transaction.
        They must not await while holding it.
        """
        return self._get_binding_lease(task_id, agent)

    def _set_active_locked(
        self, task_id: str, agent: str, session_id: str, *, org_slug: str | None,
        recovery: bool,
    ) -> Callable[[], None] | None:
        """Install one server-selected generation while holding its binding lease.

        An ordinary publication that displaces an in-flight recovery must also
        revoke that recovery's already-registered opaque containment control.
        The supervisor owns the resulting first-wins cancellation and pending
        handle abandonment; this tracker only preserves generation ownership.
        """
        with self._lock:
            old_session_id = self._active.get((task_id, agent))
            old_recovery_cancel = None
            if (
                old_session_id is not None
                and old_session_id != session_id
                and old_session_id in self._recovery_sessions
                and not recovery
            ):
                old_recovery_cancel = self._cancel_controls.get(
                    (task_id, agent), {}
                ).get(old_session_id)
            if old_session_id is not None and old_session_id != session_id:
                self._pids.pop((task_id, agent), None)
                self._cancel_controls.pop((task_id, agent), None)
                self._context_by_session.pop(old_session_id, None)
                self._recovery_sessions.discard(old_session_id)
                self._recovery_deadlines.pop(old_session_id, None)
            self._active[(task_id, agent)] = session_id
            # An ordinary replacement is always ordinary, including a same-id
            # re-publication after a prior recovery marker.
            if recovery:
                self._recovery_sessions.add(session_id)
            else:
                self._recovery_sessions.discard(session_id)
                self._recovery_deadlines.pop(session_id, None)
            if org_slug is not None:
                self._context_by_session[session_id] = (org_slug, task_id, agent)
            return old_recovery_cancel

    def set_active(self, task_id: str, agent: str, session_id: str, *, org_slug: str | None = None) -> None:
        binding_lease = self._get_binding_lease(task_id, agent)
        with binding_lease:
            superseded_recovery_cancel = self._set_active_locked(
                task_id, agent, session_id, org_slug=org_slug, recovery=False,
            )
            if superseded_recovery_cancel is not None:
                superseded_recovery_cancel()

    def register_recovery_session(
        self, task_id: str, agent: str, session_id: str, *, org_slug: str | None = None,
        recovery_deadline_monotonic: float | None = None,
    ) -> None:
        """Atomically publish the server-authorized recovery generation.

        This deliberately has no request/provider-purpose parameter: only the
        recovery launcher may select this registration seam.
        """
        binding_lease = self._get_binding_lease(task_id, agent)
        with binding_lease:
            self._set_active_locked(task_id, agent, session_id, org_slug=org_slug, recovery=True)
            if recovery_deadline_monotonic is not None:
                self._recovery_deadlines[session_id] = recovery_deadline_monotonic

    def publish_recovery_session(
        self, task_id: str, agent: str, session_id: str, *, org_slug: str | None,
        publish: Callable[[], bool], recovery_deadline_monotonic: float | None = None,
    ) -> bool:
        """Atomically pair the durable recovery CAS with tracker visibility.

        ``publish`` must be synchronous: callback/cancellation paths use this
        same lease and no await may occur while it is held.
        """
        binding_lease = self._get_binding_lease(task_id, agent)
        with binding_lease:
            if not publish():
                return False
            self._set_active_locked(task_id, agent, session_id, org_slug=org_slug, recovery=True)
            if recovery_deadline_monotonic is not None:
                self._recovery_deadlines[session_id] = recovery_deadline_monotonic
            return True

    def get_active(self, task_id: str, agent: str) -> str | None:
        with self._lock:
            return self._active.get((task_id, agent))

    def mark_recovery_session(self, task_id: str, agent: str, session_id: str) -> bool:
        """Mark only the current server-owned generation as recovery purpose."""
        with self._lock:
            if self._active.get((task_id, agent)) != session_id:
                return False
            self._recovery_sessions.add(session_id)
            return True

    def is_recovery_session(self, task_id: str, agent: str, session_id: str) -> bool:
        """True only for the exact currently-active recovery generation."""
        with self._lock:
            return self._active.get((task_id, agent)) == session_id and session_id in self._recovery_sessions

    def recovery_deadline_monotonic(self, task_id: str, agent: str, session_id: str) -> float | None:
        """Return the live server-owned deadline only for the active recovery."""
        with self._lock:
            if self._active.get((task_id, agent)) != session_id or session_id not in self._recovery_sessions:
                return None
            return self._recovery_deadlines.get(session_id)

    def get_by_session(self, session_id: str) -> tuple[str, str] | None:
        """Reverse lookup: given an opaque session_id, return (task_id, agent_name).

        Returns None when the session_id is not active, expired, or unknown.
        When multiple (task_id, agent) pairs share the same session_id
        (should not happen with UUID-v4 session ids), returns the first match.

        For four-part provenance, use get_context_by_session() which also
        returns the org_slug when available.
        """
        with self._lock:
            for (task_id, agent), sid in self._active.items():
                if sid == session_id:
                    return task_id, agent
            return None

    def get_context_by_session(self, session_id: str) -> tuple[str, str, str] | None:
        """Return (org_slug, task_id, agent_name) for an opaque session_id.

        Only populated when the caller of set_active() supplied org_slug.
        Returns None for unknown, inactive, expired, or context-free sessions.
        """
        with self._lock:
            return self._context_by_session.get(session_id)

    def secret_read_context(self, session_id: str, *, timeout: float) -> tuple[
        tuple[str, str, str] | None, tuple[tuple[str, str, Lock], ...]
    ]:
        """Bounded snapshot of the existing context and exact binding leases.

        Secret reads must not wait indefinitely behind a Pause/thread-release
        COMMIT holding this registry mutex. The caller acquires these SAME
        generation leases, then renews the snapshot under its DB/move interval.
        No registration, mutation or alternate identity authority is added.
        """
        if not self._lock.acquire(timeout=timeout):
            raise TimeoutError('session_registry_busy')
        try:
            return self._context_by_session.get(session_id), tuple(
                (task, agent, self._binding_leases[(task, agent)])
                for (task, agent), sid in self._active.items() if sid == session_id)
        finally:
            self._lock.release()

    def set_pid(self, task_id: str, agent: str, session_id: str, pid: int) -> None:
        """Register the OS pid for an already-set-active session.

        Called from the executor's on_started callback after Popen returns,
        carrying the owning invocation's session_id. The pid is stored under
        the (task_id, agent, session_id) generation: a superseded
        invocation's late registration is rejected (no-op) and can never
        overwrite the newer generation's diagnostic pid. If `set_active`
        hasn't been called yet (unit tests, odd ordering), the pid is still
        stored — lookups resolve through the active generation only, which is
        fine because cancel only needs the current generation's pid.
        """
        binding_lease = self._get_binding_lease(task_id, agent)
        with binding_lease:
            with self._lock:
                active = self._active.get((task_id, agent))
                if active is None or active == session_id:
                    self._pids.setdefault((task_id, agent), {})[session_id] = pid

    def get_pid(self, task_id: str, agent: str) -> int | None:
        """Return the diagnostic pid of the CURRENTLY active session, or None.

        Resolves through the active generation only — a superseded or
        orphaned generation's pid is never reported.
        """
        with self._lock:
            active = self._active.get((task_id, agent))
            if active is None:
                return None
            by_session = self._pids.get((task_id, agent))
            if by_session is None:
                return None
            return by_session.get(active)

    def iter_task_pids(self, task_id: str) -> list[tuple[str, int]]:
        """Return (agent, pid) for every CURRENTLY active session's pid under ``task_id``.

        Diagnostic/restart evidence only for wired sessions — cancellation
        goes through the opaque control (see :meth:`set_cancel_control` /
        :meth:`iter_task_cancel_controls`), never a bare PID signal. A
        superseded/orphaned generation's pid is never reported. Returns a
        snapshot — safe to iterate without holding the lock.
        """
        with self._lock:
            result: list[tuple[str, int]] = []
            for (tid, agent), by_session in self._pids.items():
                if tid != task_id:
                    continue
                active = self._active.get((tid, agent))
                if active is None:
                    continue
                pid = by_session.get(active)
                if pid is not None:
                    result.append((agent, pid))
            return result

    def set_cancel_control(self, task_id: str, agent: str, session_id: str, cancel: Callable[[], None]) -> None:
        """Register the opaque cancellation control for a wired session.

        ``cancel`` is the logical invocation's ``CancellationToken.cancel``
        (drives the supervisor's containment handle), registered by the
        invocation that owns ``session_id`` BEFORE it enters admission so the
        cancel route can cancel a queued request without launch. The control
        is stored under the (task_id, agent, session_id) generation: a
        superseded invocation's late registration is rejected (no-op) and can
        never overwrite the newer generation's control. Latest-wins only
        WITHIN a generation, mirroring ``set_active``.
        """
        binding_lease = self._get_binding_lease(task_id, agent)
        with binding_lease:
            with self._lock:
                active = self._active.get((task_id, agent))
                if active is None or active == session_id:
                    self._cancel_controls.setdefault((task_id, agent), {})[session_id] = cancel

    def get_cancel_control(self, task_id: str, agent: str) -> Callable[[], None] | None:
        """Return the opaque control of the CURRENTLY active session, or None.

        Resolves through the active generation only — cancellation can never
        invoke an old/already-terminal token.
        """
        with self._lock:
            active = self._active.get((task_id, agent))
            if active is None:
                return None
            by_session = self._cancel_controls.get((task_id, agent))
            if by_session is None:
                return None
            return by_session.get(active)

    def iter_task_cancel_controls(self, task_id: str) -> list[tuple[str, Callable[[], None]]]:
        """Return (agent, cancel) for every CURRENTLY active session's control under ``task_id``.

        Used by /cancel to drive containment teardown for the whole subtree —
        only the active generation's control per (task, agent), so a stale or
        already-terminal token is never invoked. Returns a snapshot — safe to
        iterate without holding the lock.
        """
        with self._lock:
            result: list[tuple[str, Callable[[], None]]] = []
            for (tid, agent), by_session in self._cancel_controls.items():
                if tid != task_id:
                    continue
                active = self._active.get((tid, agent))
                if active is None:
                    continue
                cancel = by_session.get(active)
                if cancel is not None:
                    result.append((agent, cancel))
            return result

    def count_active(self) -> int:
        with self._lock:
            return len(self._active)

    def iter_active(self) -> list[tuple[str, str, str]]:
        """Snapshot of ``(task_id, agent_name, session_id)`` per active session.

        Read-only advisory accessor (THR-195 / TASK-5971): lets the daemon
        report live sessions by agent without exposing the tracker's internal
        maps. Returns a snapshot safe to iterate without holding the lock.
        """
        with self._lock:
            return [
                (task_id, agent, session_id)
                for (task_id, agent), session_id in self._active.items()
            ]

    @contextmanager
    def _pause_capture_guard(self, bindings: set[tuple[str, str, str]]) -> Iterator[None]:
        """Freeze current ordinary bindings through the owned Pause COMMIT.

        TaskPauseStore enters this leaf mutex after its root/DB writer. All
        tracker mutations release it before acquiring binding/root/DB locks;
        no binding lease, await, host operation or callback belongs inside.
        The caller still requires durable real-running and purpose evidence:
        registration alone supplies no job entitlement.
        """
        with self._lock:
            bindings.update(
                (task_id, agent, session_id)
                for (task_id, agent), session_id in self._active.items()
                if session_id not in self._recovery_sessions
            )
            yield

    def clear(self, task_id: str, agent: str) -> None:
        binding_lease = self._get_binding_lease(task_id, agent)
        with binding_lease:
            with self._lock:
                old_session_id = self._active.pop((task_id, agent), None)
                self._pids.pop((task_id, agent), None)
                # The opaque cancel control dies with the session — a stale
                # control must never cancel a later session of the same pair.
                self._cancel_controls.pop((task_id, agent), None)
                if old_session_id is not None:
                    # Invalidate the cleared session's context so completed/
                    # cancelled/revoked opaque capabilities cannot create B2 custom skills.
                    self._context_by_session.pop(old_session_id, None)
                    self._recovery_sessions.discard(old_session_id)
                    self._recovery_deadlines.pop(old_session_id, None)

    def clear_if_active_session(self, task_id: str, agent: str, session_id: str) -> bool:
        """Clear the session binding only when it still belongs to ``session_id``.

        THR-207 task-producer terminal cleanup: the supervisor's terminal hook
        calls this on every final terminal path so the opaque cancel control,
        PID diagnostic, and active-session record die with the invocation.
        Ownership/generation-safe: a NEWER logical invocation for the same
        (task_id, agent) supersedes ``set_active`` with its own session_id, so
        this guard refuses to clear a newer session — an old attempt can never
        wipe a newer attempt's control/pid/session. Returns True when the
        binding was cleared, False when it was absent or owned by a different
        (newer) session.
        """
        binding_lease = self._get_binding_lease(task_id, agent)
        with binding_lease:
            with self._lock:
                if self._active.get((task_id, agent)) != session_id:
                    return False
                old_session_id = self._active.pop((task_id, agent), None)
                self._pids.pop((task_id, agent), None)
                # The opaque cancel control dies with the session — a stale
                # control must never cancel a later session of the same pair.
                self._cancel_controls.pop((task_id, agent), None)
                if old_session_id is not None:
                    # Invalidate the cleared session's context so completed/
                    # cancelled/revoked opaque capabilities cannot create B2 custom skills.
                    self._context_by_session.pop(old_session_id, None)
                    self._recovery_sessions.discard(old_session_id)
                    self._recovery_deadlines.pop(old_session_id, None)
                return True
