"""Linux source names shared by the unprivileged launcher and verifier.

Only fixed daemon-home metadata crosses the privilege boundary. YAML belongs
to the user. No resolve() before component checks, even for a missing leaf.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import pwd
import stat


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("source evidence unavailable")


def passwd_entry(uid: int) -> pwd.struct_passwd:
    require(1000 <= uid < 2**32 - 1)
    row, = (r for r in pwd.getpwall() if r.pw_uid == uid)
    canonical(row.pw_dir)
    return row


def canonical(name: str) -> Path:
    path = Path(name)
    require(path.anchor == "/" and str(path) == name and ".." not in path.parts
            and name.isprintable() and 2 <= len(path.parts) <= 128)
    return path


def identity(info):
    return info.st_dev, info.st_ino


def signature(info):
    return (*identity(info), info.st_mode, info.st_size, info.st_ctime_ns, info.st_mtime_ns)


def _mount(fd):
    with open(f"/proc/self/fdinfo/{fd}", "rb") as stream:
        line, = (x for x in stream.read(4096).splitlines() if x.startswith(b"mnt_id:"))
        return int(line.split()[1])


@contextmanager
def directory(path: Path, uid: int, *, private=False, view="self", ancestors=None):
    """Reject links, writable ancestry and nested mount aliases (even bind mounts)."""
    canonical(str(path))
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(f"/proc/{view}/root", os.O_PATH | os.O_DIRECTORY)
    try:
        owned = secluded = False
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            old, fd = fd, child
            try:
                if owned or os.fstat(fd).st_uid == uid:
                    require(_mount(fd) == _mount(old))
            finally:
                os.close(old)
            info = os.fstat(fd)
            require(info.st_uid in {0, uid} and not info.st_mode & 0o022)
            if ancestors is not None:
                ancestors.add(identity(info))
            owned |= info.st_uid == uid
            secluded |= info.st_uid == uid and not info.st_mode & 0o077
        require(info.st_uid == uid and (not private or secluded))
        yield fd
    finally:
        os.close(fd)


def inspect_file(parent, name, uid, *, limit=None, read=False, missing=False):
    try:
        fd = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    except FileNotFoundError:
        if missing:
            return None, None
        raise
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == uid
                and not info.st_mode & 0o022 and _mount(fd) == _mount(parent))
        if name == "daemon.token":
            require(stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= 4096)
        require(limit is None or info.st_size <= limit)
        data = None
        if read:
            with open(f"/proc/self/fd/{fd}", "rb", buffering=0) as stream:
                data = stream.read(limit + 1)
            require(len(data) == info.st_size and signature(os.fstat(fd)) == signature(info))
        return signature(info), data
    finally:
        os.close(fd)


def user_home():
    uid = os.getuid()
    require(uid == os.geteuid())
    home = Path(passwd_entry(uid).pw_dir)
    # Only the default packaged layout is identified by this profile. The
    # installed inventory must independently refuse custom/unknown bindings.
    require(os.environ.get("XDG_DATA_HOME", str(home / ".local/share")) == str(home / ".local/share"))
    daemon = home / ".happyranch"
    require(os.environ.get("HOME") == str(home)
            and os.environ.get("HAPPYRANCH_DAEMON_HOME", str(daemon)) == str(daemon))
    with directory(home, uid):
        pass
    return daemon
