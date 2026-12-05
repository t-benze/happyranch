"""Per-org upload background ownership. No HTTP or activation surface."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from runtime.infrastructure.thread_file_capacity import UploadCode, UploadConfiguration, UploadError
from runtime.infrastructure.thread_file_upload_service import ReferenceCheck

if TYPE_CHECKING:
    from runtime.daemon.lifetime_lock import LockProof
    from runtime.daemon.org_state import OrgState
    from runtime.daemon.state import DaemonState

logger = logging.getLogger(__name__)
_KEYS = ("private_thread_storage", "private_thread_free_disk_floor_bytes", "large_thread_uploads_enabled")


def read_configuration(path: Path) -> UploadConfiguration:
    """Read exactly three file-only keys once. Never log input or exceptions."""
    try:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return UploadConfiguration.from_mapping({})
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise ValueError
        values = {key: raw[key] for key in _KEYS if key in raw}
        if not values:
            return UploadConfiguration.from_mapping({})
        if len(values) != len(_KEYS) or any(values[key] is None for key in _KEYS):
            raise ValueError
        return UploadConfiguration.from_mapping(values)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError, UploadError):
        logger.warning("Thread upload configuration unavailable; uploads remain unconfigured")
        return UploadConfiguration.from_mapping({})


def reference_check_for(org: OrgState) -> ReferenceCheck | None:
    """Explicit org initialization, before upload recovery or request admission."""
    from runtime.infrastructure.thread_message_operations import install_send_schema, ThreadMessageOperations
    install_send_schema(org.db)
    owner = ThreadMessageOperations(org.db)
    org.db._thread_message_operations = owner
    return owner.referenced


def settle_sends_before_recovery(org: OrgState, proof: LockProof) -> int:
    """One bounded, fenced startup slice; zero means upload recovery may start."""
    return org.db._thread_message_operations.settle(org.thread_file_uploads, proof)


async def _native(call: Any, *args: Any, **kwargs: Any) -> Any:
    """Caller cancellation cannot release the org reader before native return."""
    worker = asyncio.create_task(asyncio.to_thread(call, *args, **kwargs))
    cancellation = None
    while not worker.done():
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError as exc:
            cancellation = cancellation or exc
    result = worker.result()
    if cancellation is not None:
        raise cancellation
    return result


class ThreadFileLifecycle:
    """One independent, joined background worker per org; idle uses a timer.

    Active passes retain the existing DaemonState org reader, so synchronous
    remove/swap refuses before fencing anything. An idle owner has no worker
    to drain and can be closed synchronously by the existing swap path.
    """

    def __init__(self, state: DaemonState, org: OrgState, proof: LockProof | None) -> None:
        self.state, self.org, self.proof = state, org, proof
        self.task: asyncio.Task | None = None
        self.timer: asyncio.TimerHandle | None = None
        self.stopping = False
        self.settled_sends = False
        self.recovery_allowed = True
        self.next_expiry = 0.0

    def start(self) -> None:
        if self.stopping or self.state._runner_shutdown or self.org._runner_admission_closed:
            return
        if self.task is None and self.timer is None:
            self.task = asyncio.create_task(self._run(), name="thread-file-lifecycle:" + self.org.slug)

    def assert_idle(self) -> None:
        from runtime.daemon.org_state import _OrgBusyError
        if self.task is not None:
            raise _OrgBusyError("thread_file_worker_in_flight")

    def close_idle(self) -> None:
        self.assert_idle()
        self.stopping = True
        self.org.db._thread_message_operations.close()
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    async def stop(self) -> None:
        self.stopping = True
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        task = self.task
        if task is not None:
            # Cooperative stop finishes the current slice; it never cancels a
            # native Future or marks its durable upload failed.
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
            task.result()
        self.org.db._thread_message_operations.close()

    def _due(self) -> None:
        self.timer = None
        self.start()

    async def _expire(self) -> None:
        loop = asyncio.get_running_loop()
        if loop.time() >= self.next_expiry:
            self.next_expiry = loop.time() + 60
            await _native(self.org.thread_file_uploads.expire_due, max_seconds=1.0)

    def _refresh_slice(self, restart: bool) -> str:
        service = self.org.thread_file_uploads
        def cursor() -> object:
            with self.org.db._lock:
                row = self.org.db._conn.execute(
                    "SELECT cursor_json FROM thread_file_usage_v1 WHERE usage_id='@inventory'").fetchone()
                return row[0] if row else None
        before = cursor()
        try:
            service.refresh_usage(restart=restart)
            return "complete"
        except UploadError as exc:
            if exc.code != UploadCode.USAGE_UNAVAILABLE:
                raise
            # Ordinary incomplete slices change their persisted cursor. An
            # unsafe/invalidated epoch cannot progress and needs a fresh one.
            after = cursor()
            if after != before:
                import json
                if json.loads(after)["phase"] in ("walk", "verify"):
                    return "progress"
            return "restart"

    async def _run(self) -> None:
        try:
            if self.stopping:
                return
            with self.state.capture_orgs((self.org.slug,), original=self.org):
                service = self.org.thread_file_uploads
                if not self.settled_sends:
                    from runtime.daemon.lifetime_lock import LockProof
                    if type(self.proof) is LockProof and self.proof.proven is True:
                        while not self.stopping:
                            pending = await _native(settle_sends_before_recovery, self.org, self.proof)
                            if not pending:
                                self.settled_sends = True
                                break
                            await asyncio.sleep(0.05)
                        if self.stopping:
                            return
                    else:
                        pending = await _native(self.org.db._thread_message_operations.pending)
                        if pending:
                            self.recovery_allowed = False
                            logger.warning("Thread send recovery deferred until daemon restart; counted sends=%d", pending)
                            return
                        # A later attach may observe an empty send journal,
                        # but cannot settle a previous owner's unfinished send.
                        self.settled_sends = True
                previous = None
                stalls = 0
                while self.recovery_allowed and not self.stopping:
                    started = asyncio.get_running_loop().time()
                    result = await _native(service.recover, self.proof, max_seconds=1.0)
                    if not result.proven:
                        self.recovery_allowed = False
                        if result.pending:
                            logger.warning("Thread upload recovery deferred until daemon restart; counted rows=%d", result.pending)
                        break
                    if result.pending == 0:
                        break
                    progress = (result.pending, result.settled, result.held, result.pinned)
                    stalls = stalls + 1 if progress == previous and asyncio.get_running_loop().time() - started < 0.05 else 0
                    previous = progress
                    if stalls >= 3:
                        logger.warning("Thread upload recovery deferred after no progress")
                        return
                    # Busy operations and repeated no-progress slices cannot
                    # spin. Other orgs each have their own independent worker.
                    await asyncio.sleep(0.05)
                if self.stopping:
                    return
                await self._expire()
                config = service.configuration
                if config.private_thread_storage is None or config.private_thread_free_disk_floor_bytes is None:
                    return
                restarted = False
                restart = True
                while not self.stopping:
                    outcome = await _native(self._refresh_slice, restart)
                    restart = False
                    if outcome == "complete":
                        usage = await _native(service.capacity.usage, config)
                        if usage.warning:
                            logger.warning(
                                "Private thread storage warning; org=%s used_bytes=%d reserved_bytes=%d warning_bytes=%d",
                                self.org.slug, usage.used_bytes, usage.reserved_bytes,
                                config.private_thread_storage.warning_bytes,
                            )
                        break
                    if outcome == "restart":
                        if restarted:
                            logger.warning("Thread upload usage refresh deferred")
                            break  # one restart per pass, then minute backoff
                        restart = restarted = True
                    await self._expire()
                    await asyncio.sleep(0.01)
        except Exception:
            # No paths, cells, authored metadata or exception strings in logs.
            logger.warning("Thread upload lifecycle pass deferred")
        finally:
            self.task = None
            if not self.stopping and not self.state._runner_shutdown:
                self.timer = asyncio.get_running_loop().call_later(60, self._due)
