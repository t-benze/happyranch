"""User-only preflight, selection guard and post-ASGI lifecycle channel."""
from __future__ import annotations

import hashlib
import os
import re
import select
import socket
from pathlib import Path
import threading

import yaml

from runtime.config import Settings
from runtime.remote_access.source_files import (
    canonical, directory, identity, inspect_file, require, user_home,
)


def _registry(data: bytes | None) -> list[Path]:
    if data is None:
        return []
    node = yaml.compose(data, Loader=yaml.SafeLoader)
    require(isinstance(node, yaml.MappingNode))
    keys = [key.value for key, _ in node.value]
    require(len(keys) == len(set(keys)) and set(keys) <= {"active", "registered"})
    obj = yaml.safe_load(data)
    registered = obj.get("registered", [])
    active = obj.get("active")
    require(isinstance(registered, list) and len(registered) <= 128)
    if active is not None:
        require(active in registered)
    return [canonical(p) for p in ([active] if active else []) + registered]


def _runtime(root, uid):
    with directory(root, uid, private=True) as fd:
        marker, _ = inspect_file(fd, "happyranch.yaml", uid, limit=65536)
        with directory(root / "orgs", uid):
            pass
        return identity(os.fstat(fd)), marker


def _selection(*, before=False):
    uid = os.getuid()
    home = user_home()
    release = home.parent / ".local/share/happyranch"
    # A reversed alias (e.g. a symlink FROM the release runtime) is unsafe too.
    for folder in (release, release / "runtime", home / "logs"):
        try:
            with directory(folder, uid) as fd:
                if folder == home / "logs":
                    inspect_file(fd, "daemon-stacks.log", uid, missing=True)
        except FileNotFoundError:
            pass
    home.mkdir(mode=0o700, exist_ok=True)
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
        config, _ = inspect_file(fd, "config.yaml", uid, limit=1 << 20, missing=True)
        registry, raw = inspect_file(fd, "runtimes.yaml", uid, limit=65536, read=True, missing=True)
    roots = _registry(raw)
    target = roots[0] if roots else home / "runtime"
    runtime = None
    for root in set(roots or [target]):
        require(not root.is_relative_to(release) and not release.is_relative_to(root)
                and not home.is_relative_to(root))
        if not roots:
            try:
                root.lstat()
            except FileNotFoundError:
                continue
        checked = _runtime(root, uid)
        if root == target:
            runtime = checked
    settings = Settings()
    require(settings.daemon_bind_host == "127.0.0.1" and 0 <= settings.daemon_port <= 65535)
    return (identity(info), config, settings.daemon_port, target), registry, runtime


def _fingerprint(selection):
    return hashlib.sha256(repr(selection).encode()).hexdigest()


class Launch:
    def __init__(self):
        require(select.select([0], [], [], 2)[0] and os.getuid() >= 1000)
        frame = os.read(0, 193)
        # One atomic pipe write. No launch material in argv, env or descendants.
        with open(os.devnull, "rb") as null:
            os.dup2(null.fileno(), 0)
        require(re.fullmatch(b"[0-9a-f]{192}", frame) is not None)
        self._address, self._challenge = frame[:64], frame[64:128]
        self._initial = _selection(before=True)
        require(frame[128:] == _fingerprint(self._initial).encode())

    def locked(self):
        require(_selection() == self._initial)

    def before_bind(self, settings, state):
        self._ready = _selection()
        stable, _, runtime = self._initial
        require(self._ready[0] == stable and state.runtime.root == stable[-1]
                and settings.daemon_bind_host == "127.0.0.1" and settings.daemon_port == stable[2])
        # Normal first/default activation may write the registry under lock.
        if runtime is not None:
            require(runtime == self._ready[2])
        require(self._ready[1] is not None and self._ready[2] is not None)

    def serving(self):
        # Nothing on the event loop waits for the helper or reads user files.
        try:
            threading.Thread(target=self._serve, daemon=True, name="source-home-proof").start()
        except RuntimeError:
            return  # Fail the handshake without bringing down local service.

    def _serve(self):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as channel:
                channel.settimeout(1)
                channel.connect(b"\0hr-home-" + self._address)
                require(_selection() == self._ready)
                channel.sendall(self._challenge)
                channel.settimeout(None)
                while channel.recv(2) == b"?":
                    # The trusted side never interprets a runtime path or YAML.
                    stable, registry, runtime = self._ready
                    uid = os.getuid()
                    require(_runtime(stable[-1], uid) == runtime)
                    with directory(user_home(), uid, private=True) as fd:
                        require(identity(os.fstat(fd)) == stable[0]
                                and inspect_file(fd, "runtimes.yaml", uid)[0] == registry
                                and inspect_file(fd, "config.yaml", uid, missing=True)[0] == stable[1])
                    channel.sendall(b"!")
        except Exception:
            # Loss closes the proof, never the independently running local daemon.
            return


if __name__ == "__main__":
    try:
        print(_fingerprint(_selection(before=True)))
    except Exception:
        raise SystemExit("Source registration, settings or daemon state refused.") from None
