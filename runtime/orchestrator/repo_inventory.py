"""Bounded no-follow evidence for an owned, unpublished manage-repo stage."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import stat


@dataclass(frozen=True)
class Inventory:
    entries: int
    size: int
    digest: str


MAX_ENTRIES = 32768
MAX_BYTES = 256 * 1024 * 1024


def inventory(root: int) -> Inventory:
    digest = hashlib.sha256()
    entries = size = 0

    def metadata(info: os.stat_result) -> tuple[int, ...]:
        return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
                info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def charge(count: int) -> None:
        nonlocal size
        size += count
        if size > MAX_BYTES:
            raise ValueError("private inventory byte limit")

    def visit(directory: int) -> None:
        nonlocal entries
        before = metadata(os.fstat(directory))
        digest.update(repr(before).encode())
        names = []
        with os.scandir(directory) as children:
            for entry in children:
                entries += 1
                if entries > MAX_ENTRIES:
                    raise ValueError("private inventory entry limit")
                name = os.fsencode(entry.name)
                charge(len(name))
                names.append(name)
        for name in sorted(names):
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            expected = metadata(info)
            digest.update(repr((name, expected)).encode())
            if stat.S_ISLNK(info.st_mode):
                target = os.readlink(name, dir_fd=directory)
                charge(len(target))
                digest.update(hashlib.sha256(target).digest())
            else:
                subdir = stat.S_ISDIR(info.st_mode)
                if not subdir and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                    raise ValueError("unowned private entry")
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                fd = os.open(name, flags | (os.O_DIRECTORY if subdir else 0), dir_fd=directory)
                try:
                    if metadata(os.fstat(fd)) != expected:
                        raise ValueError("private entry replaced")
                    if subdir:
                        visit(fd)
                    else:
                        content = hashlib.sha256()
                        while chunk := os.read(fd, 65536):
                            charge(len(chunk))
                            content.update(chunk)
                        digest.update(content.digest())
                    if metadata(os.fstat(fd)) != expected:
                        raise ValueError("private entry changed")
                finally:
                    os.close(fd)
            if metadata(os.stat(name, dir_fd=directory, follow_symlinks=False)) != expected:
                raise ValueError("private entry moved")
        if metadata(os.fstat(directory)) != before:
            raise ValueError("private directory changed")
        digest.update(b"/")

    visit(root)
    return Inventory(entries, size, digest.hexdigest())
