"""User-only preflight, selection guard and post-ASGI lifecycle channel."""
from __future__ import annotations

import hashlib
import os
import re
import select
import socket
from pathlib import Path
import threading
from typing import NamedTuple

import yaml

from runtime import config_input
from runtime.daemon import runtimes
from runtime.remote_access.source_files import (
    canonical, directory, identity, inspect_file, require, signature, user_home,
)
from runtime.runtime import RuntimeDir


def _registry(data: bytes | None) -> runtimes.RegistryState:
    if data is None:
        return runtimes.RegistryState()
    node = yaml.compose(data, Loader=yaml.SafeLoader)
    require(isinstance(node, yaml.MappingNode))
    keys = [key.value for key, _ in node.value]
    require(len(keys) == len(set(keys)) and set(keys) <= {"active", "registered"})
    for key, value in node.value:
        if key.value == "registered":
            require(isinstance(value, yaml.SequenceNode) and len(value.value) <= 128
                    and all(isinstance(v, yaml.ScalarNode) for v in value.value))
        else:
            require(isinstance(value, yaml.ScalarNode))
    obj = yaml.safe_load(data)
    registered = obj.get("registered", [])
    active = obj.get("active")
    require(isinstance(registered, list) and len(registered) <= 128)
    if active is not None:
        require(active in registered)
    return runtimes.RegistryState(canonical(active) if active is not None else None,
                                  [canonical(p) for p in registered])


def _target(home: Path, state: runtimes.RegistryState) -> Path:
    return state.active or (state.registered[0] if state.registered else home / "runtime")


class _Name(NamedTuple):
    path: Path
    inode: tuple[int, int] | None
    ancestors: tuple[tuple[int, int], ...]

    def disjoint(self, other: _Name) -> None:
        require(not self.path.is_relative_to(other.path) and not other.path.is_relative_to(self.path)
                and self.inode not in other.ancestors and other.inode not in self.ancestors)


def _name(path: Path, uid: int) -> _Name:
    # Even absent history must have safe existing components. Compare opened
    # ancestors too, including on filesystems with case-insensitive names.
    seen = set()
    try:
        with directory(path, uid, ancestors=seen) as fd:
            inode = identity(os.fstat(fd))
    except FileNotFoundError:
        inode = None
    return _Name(path, inode, tuple(sorted(seen)))


def _packaged(home: Path, uid: int) -> tuple:
    release = home.parent / ".local/share/happyranch"
    folder = _name(release, uid)
    registry = raw = None
    if folder.inode is not None:
        with directory(release, uid) as fd:
            require(identity(os.fstat(fd)) == folder.inode)
            registry, raw = inspect_file(fd, "runtimes.yaml", uid, limit=65536, read=True, missing=True)
    state = _registry(raw)
    default = _name(release / "runtime", uid)
    selected = _name(_target(release, state), uid) if state.registered else default
    require(not state.registered or selected.inode is not None)
    return registry, (folder, default, selected)


def _runtime(root: Path, uid: int) -> tuple:
    with directory(root, uid, private=True) as fd:
        marker, data = inspect_file(fd, "happyranch.yaml", uid, limit=65536, read=True)
        RuntimeDir.validate_marker(root, data.decode())
        with directory(root / "orgs", uid) as orgs:
            return identity(os.fstat(fd)), marker, identity(os.fstat(orgs))


def _selection(*, before: bool = False) -> tuple:
    uid = os.getuid()
    home = user_home()
    packaged = _packaged(home, uid)
    source = _name(home, uid)
    for name in packaged[1]:
        source.disjoint(name)
    try:
        with directory(home / "logs", uid) as fd:
            inspect_file(fd, "daemon-stacks.log", uid, missing=True)
    except FileNotFoundError:
        pass
    if before and source.inode is None:
        home.mkdir(mode=0o700)
    with directory(home, uid, private=True) as fd:
        info = os.fstat(fd)
        require(not info.st_mode & 0o077)
        for name in ("daemon.lock", "daemon.lock.pid", "daemon.port", "daemon.token", "daemon.log"):
            inspect_file(fd, name, uid, missing=True)
        _, pid = inspect_file(fd, "daemon.pid", uid, limit=64, read=True, missing=True)
        if before and pid is not None:
            require(re.fullmatch(rb"[1-9][0-9]{0,9}\n?", pid) is not None)
            try:
                os.kill(int(pid), 0)
            except ProcessLookupError:
                pass
            else:
                raise ValueError("existing daemon")
        config, data = inspect_file(fd, "config.yaml", uid, limit=1 << 20, read=True, missing=True)
        registry, raw = inspect_file(fd, "runtimes.yaml", uid, limit=65536, read=True, missing=True)
    state = _registry(raw)
    target = _target(home, state)
    selected = _name(target, uid)
    for root in set(state.registered or [target]):
        checked = selected if root == target else _name(root, uid)
        require(not home.is_relative_to(root) and identity(info) != checked.inode)
        for name in packaged[1]:
            checked.disjoint(name)
    require(not state.registered or selected.inode is not None)
    runtime = _runtime(target, uid) if selected.inode is not None else None
    require(runtime is None or runtime[0] == selected.inode)
    # The module creates its global settings at import. Supply only bytes
    # from the inspected descriptor, including for later Settings() calls.
    if config_input.source_yaml is None:
        config_input.source_yaml = data or b""
    require(config_input.source_yaml == (data or b""))
    from runtime.config import Settings
    settings = Settings()
    require(settings.daemon_bind_host == "127.0.0.1" and 0 <= settings.daemon_port <= 65535)
    return (identity(info), config, settings.daemon_port, packaged, target), (registry, state), runtime


def _activate(home_id: tuple, previous: tuple | None, state: runtimes.RegistryState) -> None:
    # Never reread a pathname to choose a runtime. Write first/default
    # activation only to the checked object, or create it exclusively.
    data = runtimes.serialize(state).encode()
    require(len(data) <= 65536)
    with directory(user_home(), os.getuid(), private=True) as folder:
        require(identity(os.fstat(folder)) == home_id)
        flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        if previous is None:
            flags |= os.O_CREAT | os.O_EXCL
        fd = os.open("runtimes.yaml", flags, 0o600, dir_fd=folder)
        with os.fdopen(fd, "wb") as stream:
            if previous is not None:
                require(signature(os.fstat(fd)) == previous)
                stream.truncate(0)
            stream.write(data)


def _fingerprint(selection):
    return hashlib.sha256(repr(selection).encode()).hexdigest()


class Launch:
    def __init__(self) -> None:
        self._initial = _selection(before=True)
        require(select.select([0], [], [], 2)[0] and os.getuid() >= 1000)
        frame = os.read(0, 193)
        # One atomic pipe write. No launch material in argv, env or descendants.
        with open(os.devnull, "rb") as null:
            os.dup2(null.fileno(), 0)
        require(re.fullmatch(b"[0-9a-f]{192}", frame) is not None)
        self._address, self._challenge = frame[:64], frame[64:128]
        require(frame[128:] == _fingerprint(self._initial).encode())
        self._withdrawn = False
        self._channel: socket.socket | None = None

    def locked(self) -> None:
        require(_selection() == self._initial)

    def load_runtime(self) -> RuntimeDir:
        self.locked()
        stable, (registry, state), previous = self._initial
        target = stable[-1]
        if previous is None:
            require(not state.registered)
            RuntimeDir.init(target)
        # _selection validates the schema from the checked marker fd.
        # RuntimeDir.load would resolve and read a second pathname here.
        runtime = RuntimeDir(target)
        require(runtime.root == target)
        current = _selection()
        require(current[:2] == self._initial[:2] and current[2] is not None)
        require(previous is None or current[2] == previous)
        if state.active is None:
            state = runtimes.RegistryState(target, state.registered or [target])
            _activate(stable[0], registry, state)
            self._loaded = _selection()
            require(self._loaded[0] == stable and self._loaded[1][1] == state
                    and self._loaded[2] == current[2])
        else:
            self._loaded = current
        return runtime

    def before_bind(self, settings, state):
        self._ready = _selection()
        stable = self._initial[0]
        require(self._ready == self._loaded and state.runtime.root == stable[-1]
                and settings.daemon_bind_host == "127.0.0.1" and settings.daemon_port == stable[2])

    def serving(self) -> None:
        # Nothing on the event loop waits for the helper or reads user files.
        try:
            threading.Thread(target=self._serve, daemon=True, name="source-home-proof").start()
        except RuntimeError:
            return  # Fail the handshake without bringing down local service.

    def withdraw(self) -> None:
        # Uvicorn is about to close the listener. Wake the sole reader and
        # signal hangup to both proof owners without waiting for the worker.
        self._withdrawn = True
        channel = self._channel
        if channel is not None:
            try:
                channel.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # The worker already closed it.

    def _serve(self) -> None:
        try:
            if self._withdrawn:
                return
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as channel:
                channel.settimeout(1)
                channel.connect(b"\0hr-home-" + self._address)
                # Publish before checking withdrawal. A concurrent shutdown
                # either sees this connected socket or prevents the handshake.
                self._channel = channel
                if self._withdrawn:
                    return
                require(_selection() == self._ready and not self._withdrawn)
                channel.sendall(self._challenge)
                channel.settimeout(None)
                while channel.recv(2) == b"?":
                    # The trusted side never interprets a runtime path or YAML.
                    require(_selection() == self._ready and not self._withdrawn)
                    channel.sendall(b"!")
        except Exception:
            # Loss closes the proof, never the independently running local daemon.
            return


if __name__ == "__main__":
    try:
        print(_fingerprint(_selection(before=True)))
    except Exception:
        raise SystemExit("Source registration, settings or daemon state refused.") from None
