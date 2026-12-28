"""Continuous Linux launch proof for the installed helper and private watcher.

A private Arm belongs to a live authenticated sender. The helper serializes
Arm creation and retains ownership through Verify and pre-consent. No service
registration, effect, persisted grant, release lookup or caller-selected port.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import re
import secrets
import select
import socket
import struct
import subprocess
import threading
import time
from contextlib import ExitStack

# Also loaded by isolated system Python, without importing the checkout or
# the connector package initializer. The installed files are trusted siblings.
if __package__:
    from . import source_files as _files
elif "_files" not in globals():
    _spec = importlib.util.spec_from_file_location("source_files", Path(__file__).with_name("source_files.py"))
    _files = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_files)
require = _files.require
_TICKS = os.sysconf("SC_CLK_TCK")
_LOOPBACK = "127.0.0.1"


class SourceRefused(OSError):
    def __init__(self):
        super().__init__("source_verification_refused")


def _read(path, limit=4096):
    with open(path, "rb") as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit)
    return data


def _sender(bus, name):
    from gi.repository import Gio, GLib

    def get(method, subject):
        result, = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                "org.freedesktop.DBus", method, GLib.Variant("(s)", (subject,)),
                                None, Gio.DBusCallFlags.NO_AUTO_START, 1000, None).unpack()
        return result

    require(name.startswith(":") and get("GetNameOwner", "ai.happyranch.RemoteAccess1")
            == bus.get_unique_name())
    credentials = get("GetConnectionCredentials", name)
    return credentials["UnixUserID"], credentials["ProcessID"]


def _process(pid, uid):
    root = Path(f"/proc/{pid}")
    fields = _read(root / "stat").rsplit(b") ", 1)[1].split()
    require(fields[0] not in (b"Z", b"X"))
    ids, = (row.split()[1:] for row in _read(root / "status", 65536).splitlines()
            if row.startswith(b"Uid:"))
    require(list(map(int, ids)) == [uid] * 4)
    for name in ("user", "pid", "net"):
        require(os.path.samefile(root / "ns" / name, "/proc/self/ns/" + name))
    return int(fields[1]), int(fields[19]), _files.identity((root / "exe").stat())


def _pin(stack, pid, uid, *, reparent=False):
    fd = os.pidfd_open(pid)
    stack.callback(os.close, fd)
    expected = _process(pid, uid)

    def check():
        observed = _process(pid, uid)
        require((observed[1:] == expected[1:] if reparent else observed == expected)
                and not select.select([fd], [], [], 0)[0])

    check()
    return expected, check, fd


def _inodes(pid, lock):
    """Require the actual exclusive FLOCK entry on the owner's matching fd."""
    dev, ino = lock[:2]
    key = f"{os.major(dev):02x}:{os.minor(dev):02x}:{ino}".encode()
    sockets = []
    held = False
    with os.scandir(f"/proc/{pid}/fd") as entries:
        for index, entry in enumerate(entries):
            require(index < 4096)
            try:
                target = os.readlink(entry.path)
                if target.startswith("socket:["):
                    sockets.append(target[8:-1])
                elif _files.identity(os.stat(entry.path)) == (dev, ino):
                    info = _read(f"/proc/{pid}/fdinfo/{entry.name}")
                    held |= any(row.split()[2:] == [b"FLOCK", b"ADVISORY", b"WRITE",
                                                   str(pid).encode(), key, b"0", b"EOF"]
                                for row in info.splitlines() if row.startswith(b"lock:"))
            except FileNotFoundError:
                continue  # unrelated descriptors close concurrently
    require(held)
    return sockets


def _tcp(port, peer, uid):
    local = f"0100007F:{port:04X}"
    listeners, accepted = [], []
    with open("/proc/self/net/tcp", encoding="ascii") as table:
        require(table.readline(512).startswith("  sl"))
        for _ in range(16385):
            line = table.readline(512)
            if not line:
                break
            require(len(line) < 512)
            fields = line.split()
            address, remote, state = fields[1:4]
            if state == "0A" and address.endswith(local[8:]):
                require(address == local and int(fields[7]) == uid)
                listeners.append(fields[9])
            if peer and state == "01" and address == local and remote == f"0100007F:{peer:04X}":
                require(int(fields[7]) == uid)
                accepted.append(fields[9])
        else:
            raise ValueError
    listener, = listeners
    require(len(accepted) <= 1)
    return listener, accepted[0] if accepted else None


def _markers(home, uid, *, before=False, view="self"):
    with _files.directory(home, uid, private=True, view=view) as fd:
        info = os.fstat(fd)
        require(not info.st_mode & 0o077)
        result = {"home": _files.identity(info)}
        for name in ("daemon.pid", "daemon.lock.pid", "daemon.port", "daemon.lock",
                     "daemon.token", "runtimes.yaml", "daemon.log"):
            marker = name in ("daemon.pid", "daemon.lock.pid", "daemon.port")
            result[name] = _files.inspect_file(fd, name, uid, missing=before,
                                               limit=64 if marker else None, read=marker)
        # Logging continues. Compare the log object, not its length.
        if result["daemon.log"][0] is not None:
            result["daemon.log"] = result["daemon.log"][0][:2]
        return result


def _probe(connection, account, remaining):
    path = Path(__file__).with_name("source_health.py")
    drop = {}
    if os.geteuid() == 0:
        require(path == Path("/opt/happyranch-desktop/bin/source_health.py"))
        drop = dict(user=account.pw_uid, group=account.pw_gid, extra_groups=[])
    else:
        require(os.geteuid() == account.pw_uid)
    subprocess.run(["/usr/bin/python3", "-I", str(path)], cwd="/", env={}, stdin=connection,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
                   timeout=min(3, remaining), **drop)


class _LiveProof:
    """Both owners run the same channel, lock, marker and accepted-socket checks."""

    def evidence(self) -> bytes:
        # A comparison only. Never reconstruct authority from a fingerprint.
        observed = (self._boot, self.uid, self._pid, _process(self._pid, self.uid)[1:],
                    self._initial, self._port, self._listener_inode)
        return hashlib.sha256(repr(observed).encode()).digest()

    def close(self):
        self._lost.set()
        self._stack.close()

    def _check(self, peer=None):
        self._current()
        self._live()
        require(_markers(self._home, self.uid, view=self._pid) == self._initial)
        self._channel.sendall(b"?")
        require(self._channel.recv(2) == b"!")
        end = time.monotonic() + 0.25
        while True:
            listener, accepted = _tcp(self._port, peer, self.uid)
            sockets = _inodes(self._pid, self._initial["daemon.lock"][0])
            require(listener == self._listener_inode and sockets.count(listener) == 1)
            if peer is None or (accepted and accepted in sockets):
                break
            require(time.monotonic() < end)
            time.sleep(0.01)
        require(_markers(self._home, self.uid) == self._initial)
        self._current()
        self._live()
        require(not select.select([self._channel], [], [], 0)[0])
        # Process and channel observations can outlive the lease. This is
        # the last check before probe, readiness, resolve or connected use.
        self._valid()

    def _verified(self, peer=None, port=None):
        if not self._guard.acquire(timeout=1):
            raise SourceRefused()
        try:
            require(self._ready)
            if peer is not None:
                require(type(peer) is int and 0 < peer <= 65535 and type(port) is int and port == self._port)
            self._check(peer)
            return self._port
        except Exception:
            self.close()
            raise SourceRefused() from None
        finally:
            self._guard.release()

    def resolve(self) -> int:
        return self._verified()

    def confirm(self, local_port: int, daemon_port: int) -> None:
        if local_port is None:
            self.close()
            raise SourceRefused()
        self._verified(local_port, daemon_port)


class Lifetime(_LiveProof):
    """Private watcher copy. The caller must authenticate the sending helper."""

    class ExitEvidence:
        """Owned by the watcher, independent of the serving descriptors."""

        fd: int | None = None
        withdrawn = False

        def close(self) -> None:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None

    def __init__(self, channel: socket.socket, pidfd: int, evidence: bytes, exit_evidence: ExitEvidence) -> None:
        self._stack = ExitStack()
        self._lost = threading.Event()
        self._guard = threading.Lock()
        self._ready = False
        self._channel = self._stack.enter_context(channel)
        self._stack.callback(os.close, pidfd)
        self._pidfd = pidfd
        try:
            self._pid, self.uid, _ = struct.unpack("3i", channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            self._home = Path(_files.passwd_entry(self.uid).pw_dir) / ".happyranch"
            self._boot = _read("/proc/sys/kernel/random/boot_id")
            _, self._live, _ = _pin(self._stack, self._pid, self.uid, reparent=True)
            # Independently acquired pidfd and the transferred description
            # must still name the same process in our PID namespace.
            require(re.search(rb"^Pid:\s*" + str(self._pid).encode() + rb"$",
                              _read(f"/proc/self/fdinfo/{pidfd}"), re.M))
            self._initial = _markers(self._home, self.uid)
            self._port = int(self._initial["daemon.port"][1])
            self._listener_inode, _ = _tcp(self._port, None, self.uid)
            require(secrets.compare_digest(evidence, self.evidence()))
            channel.settimeout(1)
            self._exit = exit_evidence
            self._exit.fd = os.dup(pidfd)
            self._check()
            self._ready = True
        except Exception:
            self.close()
            raise SourceRefused() from None

    def _check(self, peer: int | None = None) -> None:
        try:
            super()._check(peer)
        except (OSError, ValueError) as error:
            # Observe the daemon's shutdown before local disposal. Never
            # consume a second reply or infer withdrawal from a refusal.
            if not isinstance(error, TimeoutError) and not self._lost.is_set():
                poll = select.poll()
                poll.register(self._channel, select.POLLRDHUP)
                self._exit.withdrawn = any(events & select.POLLRDHUP for _, events in poll.poll(0))
            raise

    def _valid(self) -> None:
        require(not self._lost.is_set())

    def _current(self) -> None:
        self._valid()
        require(self._boot == _read("/proc/sys/kernel/random/boot_id"))


class Arm(_LiveProof):
    """One authenticated bus invocation. close() also fences concurrent checks."""

    def __init__(self, bus, sender: str):
        self._stack = ExitStack()
        self._lost = threading.Event()
        self._guard = threading.Lock()
        self._bus, self._sender = bus, sender
        self._ready = self._used = self._issued = False
        try:
            self.uid, self._launcher = _sender(bus, sender)
            self._account = _files.passwd_entry(self.uid)
            self._home = Path(self._account.pw_dir) / ".happyranch"
            self._boot = _read("/proc/sys/kernel/random/boot_id")
            _, self._caller_live, _ = _pin(self._stack, self._launcher, self.uid)
            self._before = _markers(self._home, self.uid, before=True)
            require(self._before == _markers(self._home, self.uid, before=True, view=self._launcher))
            self._address, self._nonce = secrets.token_hex(32), secrets.token_hex(32)
            self._listener = self._stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET))
            self._listener.bind(b"\0hr-home-" + self._address.encode())
            self._listener.settimeout(1)
            self._listener.listen(1)
            self._deadline = time.monotonic() + 120
            self._armed = time.time_ns()
            # Avoid accepting a sibling born in the same kernel clock tick.
            self._tick = int(time.clock_gettime(time.CLOCK_BOOTTIME) * _TICKS)
            time.sleep(2 / _TICKS)
        except Exception:
            self.close()
            raise SourceRefused() from None

    def reply(self):
        if not self._guard.acquire(blocking=False):
            raise SourceRefused()
        try:
            if self._issued:
                raise SourceRefused()
            if self._lost.is_set() or time.monotonic() >= self._deadline:
                self.close()
                raise SourceRefused()
            self._issued = True
            return "source-launch-v1", self._address, self._nonce
        finally:
            self._guard.release()

    def _valid(self) -> None:
        require(time.monotonic() < self._deadline and not self._lost.is_set())

    def _current(self):
        require(not self._lost.is_set() and time.monotonic() < self._deadline
                and self._boot == _read("/proc/sys/kernel/random/boot_id")
                and _sender(self._bus, self._sender) == (self.uid, self._launcher))
        self._caller_live()
        if hasattr(self, "_uv_live"):
            self._uv_live()
        self._valid()

    def _receive(self):
        while True:
            self._current()
            if select.select([self._listener], [], [], 0.2)[0]:
                break
        channel, _ = self._listener.accept()
        self._channel = self._stack.enter_context(channel)
        self._listener.close()
        channel.settimeout(1)
        pid, uid, _ = struct.unpack("3i", channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        require(uid == self.uid and secrets.compare_digest(channel.recv(65), self._nonce.encode()))
        self._pid = pid
        (parent, start, _), self._live, self._pidfd = _pin(self._stack, pid, uid)
        require(start > self._tick)
        if parent != self._launcher:
            (grandparent, born, _), self._uv_live, _ = _pin(self._stack, parent, uid)
            require(grandparent == self._launcher and self._tick < born <= start
                    and Path(os.readlink(f"/proc/{parent}/exe")).name == "uv")
        else:
            self._uv_live = self._caller_live
        self._initial = _markers(self._home, uid)
        require(self._initial["home"] == self._before["home"])
        if self._before["daemon.log"][0] is not None:
            require(self._initial["daemon.log"] == self._before["daemon.log"])
        lock = self._before["daemon.lock"][0]
        if lock is not None:
            require(self._initial["daemon.lock"][0][:2] == lock[:2])
        if self._before["daemon.token"][0] is not None:
            require(self._initial["daemon.token"] == self._before["daemon.token"])
        for name in ("daemon.pid", "daemon.lock.pid", "daemon.port"):
            stamp, data = self._initial[name]
            require(stamp != self._before[name][0] and stamp[4] >= self._armed)
            if name == "daemon.port":
                require(re.fullmatch(rb"[1-9][0-9]{0,4}", data) is not None)
                self._port = int(data)
                require(self._port <= 65535)
            else:
                require(data.strip() == str(pid).encode())
        self._listener_inode, _ = _tcp(self._port, None, uid)

    def verify(self, sender: str):
        """Consume exactly once. A failed or expired attempt is terminal."""
        if not self._guard.acquire(blocking=False):
            raise SourceRefused()
        try:
            require(sender == self._sender and self._issued and not self._used)
            self._used = True
            self._receive()
            self._check()
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(1)
                sock.connect((_LOOPBACK, self._port))
                require(sock.getsockname()[0] == _LOOPBACK)
                self._check(sock.getsockname()[1])
                _probe(sock, self._account, self._deadline - time.monotonic())
            self._check()
            self._ready = True
        except Exception:
            self.close()
            raise SourceRefused() from None
        finally:
            self._guard.release()
