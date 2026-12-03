"""Linux process custody shared by the fixed UFW and refresh holders.

Stdlib only: the isolated distro-Python UFW supervisor loads this sibling by
its installed absolute path. This is private process plumbing, not an entry.
"""
from __future__ import annotations

import ctypes
import os
import signal


class Custody:
    def __init__(self, parent: int) -> None:
        self.cancelled = False
        signal.signal(signal.SIGTERM, self._cancel)
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or libc.prctl(36, 1, 0, 0, 0) != 0:
            raise RuntimeError('native custody')
        if os.getppid() != parent:
            raise RuntimeError('native custody')

    def _cancel(self, signum: int, frame: object) -> None:
        self.cancelled = True

    @staticmethod
    def child(parent: int) -> None:
        """Create the private group before acknowledging readiness to its holder."""
        os.setsid()
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
            raise RuntimeError('native custody')

    @staticmethod
    def reap_group(pid: int) -> int:
        """The unreaped direct child anchors its PGID until the last signal.

        The dedicated holder is a subreaper with no unrelated children. Native
        holders in other groups retain their own locks while finishing, and are
        adopted and positively waited here too. Absence of a PID is no proof.
        """
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        while True:
            try:
                waited, status = os.waitpid(pid, 0)
                break
            except InterruptedError:
                continue
        if waited != pid:
            raise RuntimeError('native custody')
        while True:
            try:
                os.waitpid(-1, 0)
            except InterruptedError:
                continue
            except ChildProcessError:
                break
        return os.waitstatus_to_exitcode(status)
