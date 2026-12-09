"""Descriptor custody for A2. No authority, database work or cleanup policy here."""
from __future__ import annotations

import ctypes
import hashlib
import os
import platform
import stat
import sys
from contextlib import contextmanager
from typing import Any, Callable, Iterator

from runtime.infrastructure.attachment_allocation_gauge import gauge

from runtime.infrastructure.thread_file_capacity import UploadCode, UploadError


def disk_backed(fd: int) -> None:
    """Native LP64 filesystem observation; unsupported/unknown layouts refuse.

    Linux rejects tmpfs/ramfs/hugetlbfs, Darwin requires local APFS/HFS. This
    qualifies storage type only, not same-user isolation or physical durability.
    """
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        raise UploadError(UploadCode.DISK_UNAVAILABLE)
    buf = ctypes.create_string_buffer(4096)
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "linux":
        call = libc.fstatfs
    elif sys.platform == "darwin":
        if platform.machine() not in ("arm64", "x86_64"):
            raise UploadError(UploadCode.DISK_UNAVAILABLE)
        call = getattr(libc, "fstatfs" + ("" if platform.machine() == "arm64" else "$INODE64"))
    else:
        raise UploadError(UploadCode.DISK_UNAVAILABLE)
    call.argtypes = (ctypes.c_int, ctypes.c_void_p)
    call.restype = ctypes.c_int
    if call(fd, buf) != 0:
        raise UploadError(UploadCode.DISK_UNAVAILABLE)
    if sys.platform == "linux":
        kind = ctypes.c_long.from_buffer(buf).value & 0xFFFFFFFF
        # Explicit disk-backed formats; unknown/FUSE/network formats fail closed.
        allowed = {0xEF53, 0x58465342, 0x9123683E, 0x2FC12FC1, 0xF2F52010}
        if kind not in allowed:
            raise UploadError(UploadCode.DISK_UNAVAILABLE)
    else:
        flags = ctypes.c_uint32.from_buffer(buf, 64).value
        kind = bytes(buf[72:88]).split(b"\0", 1)[0]
        if not flags & 0x1000 or kind not in (b"apfs", b"hfs"):
            raise UploadError(UploadCode.DISK_UNAVAILABLE)


def identity(info: os.stat_result) -> tuple[int, ...]:
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid()):
        raise UploadError(UploadCode.HELD)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class StagingFile:
    """A held directory chain and file. Only its actual worker closes it.

    Names are constant generated protocol components below a canonical UUID.
    No display name, MIME, digest or caller path is used for filesystem naming.
    """

    def __init__(self, capacity: Any, operation_id: str) -> None:
        self.capacity, self.operation_id = capacity, operation_id
        self.fd: int | None = None
        self.dirs: list[int] = []
        self.name = "part"
        self.receipt: tuple[int, ...] | None = None

    @contextmanager
    def directories(self, *, create: bool = False,
                    authorize: Callable[[], None] = lambda: None) -> Iterator[list[int]]:
        opened: list[int] = []
        with self.capacity._directory("") as threads:
            try:
                opened.append(os.dup(threads))
                for name in (".upload-staging", self.operation_id):
                    if create:
                        authorize()
                        try:
                            os.mkdir(name, 0o700, dir_fd=opened[-1])
                        except FileExistsError:
                            if name == self.operation_id:
                                raise UploadError(UploadCode.HELD) from None
                    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                 dir_fd=opened[-1])
                    opened.append(fd)
                    info = os.fstat(fd)
                    if (info.st_dev != self.capacity.device or info.st_uid != os.getuid()
                            or stat.S_IMODE(info.st_mode) != 0o700):
                        raise UploadError(UploadCode.HELD)
                yield opened
            finally:
                first_error: OSError | None = None
                while opened:
                    fd = opened.pop()
                    try:
                        os.close(fd)
                    except OSError as error:
                        if first_error is None:
                            first_error = error
                if first_error is not None:
                    raise first_error

    def create(self, authorize: Callable[[], None]) -> os.stat_result:
        with self.directories(create=True, authorize=authorize) as dirs:
            disk_backed(dirs[-1])
            authorize()
            self.fd = os.open("part", os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                              0o600, dir_fd=dirs[-1])
            self.dirs = []
            for fd in dirs:
                self.dirs.append(os.dup(fd))
        info = os.fstat(self.fd)
        self.receipt = identity(info)
        if info.st_dev != self.capacity.device:
            raise UploadError(UploadCode.HELD)
        self.verify()
        return info

    def open_ready(self, receipt: tuple[int, ...]) -> None:
        with self.directories() as dirs:
            self.fd = os.open("ready", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                              dir_fd=dirs[-1])
            self.dirs = []
            for fd in dirs:
                self.dirs.append(os.dup(fd))
        self.name, self.receipt = "ready", receipt
        self.verify()

    def open_returned(self, receipt: tuple[int, ...]) -> None:
        """Prepare a returned Ready inode; caller must hash a ctime change.

        This is not cleanup or publication authority. The returned descriptor
        still has every Ready predicate except the old ctime, and verify/digest
        pin the new stat throughout the caller's out-of-transaction proof.
        """
        with self.directories() as dirs:
            self.fd = os.open("ready", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                              dir_fd=dirs[-1])
            for fd in dirs:
                self.dirs.append(os.dup(fd))
        self.name = "ready"
        self.receipt = identity(os.fstat(self.fd))
        if self.receipt[:4] != receipt[:4]:
            raise UploadError(UploadCode.HELD)
        self.verify()

    def bound_stat(self, receipt: tuple[int, ...], thread_id: str,
                   attachment_id: str) -> os.stat_result:
        """Observe the renamed inode and absent Ready slot, without hashing."""
        for component in (thread_id, attachment_id):
            if (not isinstance(component, str) or not component or component in (".", "..")
                    or any(c in component for c in ("/", "\\", "\0"))):
                raise UploadError(UploadCode.INVALID_REQUEST)
        with self.capacity._directory(thread_id + "/attachments") as directory:
            parent = os.fstat(directory)
            if parent.st_dev != self.capacity.device or parent.st_uid != os.getuid():
                raise UploadError(UploadCode.HELD)
            fd = os.open(attachment_id, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
            try:
                info = os.fstat(fd)
                actual = identity(info)
                # Rename changes ctime; size/mtime and the owned inode cannot.
                if actual[:4] != receipt[:4] or not self.absent():
                    raise UploadError(UploadCode.HELD)
                if identity(os.stat(attachment_id, dir_fd=directory, follow_symlinks=False)) != actual:
                    raise UploadError(UploadCode.HELD)
                with self.capacity._directory(thread_id + "/attachments") as current:
                    now = os.fstat(current)
                    if ((now.st_dev, now.st_ino) != (parent.st_dev, parent.st_ino)
                            or identity(os.stat(attachment_id, dir_fd=current, follow_symlinks=False)) != actual):
                        raise UploadError(UploadCode.HELD)
                return info
            finally:
                os.close(fd)

    def open_recovery(self, row: dict[str, Any], *, cleanup: bool) -> bool:
        """Reopen only the generated names; a name never supplies inode proof.

        Rename changes ctime. Its prepared Ready proof instead requires the
        recorded dev/inode/length and a subsequent whole-file digest. Cleanup
        alone can accept one interrupted write beyond the committed extent.
        """
        try:
            with self.directories() as dirs:
                found = []
                for name in ("part", "ready"):
                    try:
                        info = os.stat(name, dir_fd=dirs[-1], follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    found.append((name, info))
                if not found:
                    if os.listdir(dirs[-1]):
                        raise UploadError(UploadCode.HELD)
                    return False
                if len(found) != 1 or set(os.listdir(dirs[-1])) != {found[0][0]}:
                    raise UploadError(UploadCode.HELD)
                name, info = found[0]
                actual = identity(info)
                recorded = (row["device"], row["inode"], row["extent_bytes"],
                            row["mtime_ns"], row["ctime_ns"])
                if row["inode"] is None or actual[:2] != recorded[:2]:
                    raise UploadError(UploadCode.HELD)
                renamed = (name == "ready" and row["state"] != "ready"
                           and (cleanup or (row["state"] == "finalizing" and not row["cancel_requested"]))
                           and row["extent_bytes"] == row["store_bytes"] == row["size_bytes"]
                           and actual[:4] == recorded[:4])
                tail = (cleanup and name == "part" and row["extent_bytes"] == row["store_bytes"]
                        and row["extent_bytes"] < actual[2] <= min(row["size_bytes"], row["extent_bytes"] + 2_097_152))
                if actual != recorded and not renamed and not tail:
                    raise UploadError(UploadCode.HELD)
                self.fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dirs[-1])
                self.name, self.receipt = name, actual
                self.dirs = []
                for fd in dirs:
                    self.dirs.append(os.dup(fd))
            self.verify()
            return True
        except FileNotFoundError:
            return False

    def remove_absent_directory(self) -> None:
        """Remove an empty slot and sync every surviving, checked parent.

        A previous process may have removed either generated directory before
        dying. Missing names do not make that removal durable by themselves.
        The caller keeps this work outside the DB writer interval.
        """
        opened: list[int] = []
        with self.capacity._directory("") as threads:
            try:
                if os.fstat(threads).st_dev != self.capacity.device:
                    raise UploadError(UploadCode.HELD)
                opened.append(os.dup(threads))
                for name in (".upload-staging", self.operation_id):
                    try:
                        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                     dir_fd=opened[-1])
                    except FileNotFoundError:
                        break
                    opened.append(fd)
                    info = os.fstat(fd)
                    if (info.st_dev != self.capacity.device or info.st_uid != os.getuid()
                            or stat.S_IMODE(info.st_mode) != 0o700):
                        raise UploadError(UploadCode.HELD)
                if len(opened) == 3:
                    if os.listdir(opened[-1]):
                        raise UploadError(UploadCode.HELD)
                    os.rmdir(self.operation_id, dir_fd=opened[-2])
                for fd in reversed(opened[:2]):
                    os.fsync(fd)
            finally:
                first_error: OSError | None = None
                while opened:
                    fd = opened.pop()
                    try:
                        os.close(fd)
                    except OSError as error:
                        if first_error is None:
                            first_error = error
                if first_error is not None:
                    raise first_error

    def verify(self) -> os.stat_result:
        if self.fd is None or self.receipt is None:
            raise UploadError(UploadCode.HELD)
        info = os.fstat(self.fd)
        if identity(info) != self.receipt:
            raise UploadError(UploadCode.HELD)
        with self.directories() as dirs:
            if any((os.fstat(a).st_dev, os.fstat(a).st_ino) !=
                   (os.fstat(b).st_dev, os.fstat(b).st_ino) for a, b in zip(dirs, self.dirs)):
                raise UploadError(UploadCode.HELD)
            found = os.stat(self.name, dir_fd=dirs[-1], follow_symlinks=False)
            if identity(found) != self.receipt:
                raise UploadError(UploadCode.HELD)
            other = "ready" if self.name == "part" else "part"
            try:
                os.stat(other, dir_fd=dirs[-1], follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise UploadError(UploadCode.HELD)
        return info

    def wrote(self) -> os.stat_result:
        # Caller verified before write and owns the only writer. Preserve the
        # actual partial extent even when a short write or ENOSPC interrupted it.
        if self.fd is None or self.receipt is None:
            raise UploadError(UploadCode.HELD)
        info = os.fstat(self.fd)
        observed = identity(info)
        if observed[:2] != self.receipt[:2]:
            raise UploadError(UploadCode.HELD)
        self.receipt = observed
        return self.verify()

    def digest(self, checkpoint: Callable[[], None]) -> tuple[int, str]:
        self.verify()
        if self.fd is None:
            raise UploadError(UploadCode.HELD)
        digest = hashlib.sha256()
        offset = 0
        next_checkpoint = 0
        while True:
            if offset >= next_checkpoint:
                checkpoint()
                next_checkpoint = offset + 2 * 1024 * 1024
            with gauge.lease("upload_processing") as allocation:
                block = os.pread(self.fd, 64 * 1024, offset)
                allocation.buffers(block)
                if not block:
                    break
                offset += len(block)
                digest.update(block)
                del block
        checkpoint()
        self.verify()
        return offset, digest.hexdigest()

    def sync(self) -> None:
        self.verify()
        if self.fd is None:
            raise UploadError(UploadCode.HELD)
        os.fsync(self.fd)
        for fd in reversed(self.dirs):
            os.fsync(fd)

    def rename(self, authorize: Callable[[], None]) -> None:
        self.verify()
        authorize()
        # The private generated directory has exactly one owned name. Refuse
        # an existing target; cooperative publishers serialize on the operation.
        libc = ctypes.CDLL(None, use_errno=True)
        if sys.platform == "linux":
            rename = getattr(libc, "renameat2", None)
            flag = 1  # RENAME_NOREPLACE
        elif sys.platform == "darwin":
            rename = getattr(libc, "renameatx_np", None)
            flag = 4  # RENAME_EXCL
        else:
            raise UploadError(UploadCode.DISK_UNAVAILABLE)
        if rename is None:
            raise UploadError(UploadCode.DISK_UNAVAILABLE)
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        if rename(self.dirs[-1], b"part", self.dirs[-1], b"ready", flag) != 0:
            raise UploadError(UploadCode.HELD)
        self.name = "ready"
        if self.fd is None:
            raise UploadError(UploadCode.HELD)
        self.receipt = identity(os.fstat(self.fd))
        self.verify()
        for fd in reversed(self.dirs):
            os.fsync(fd)

    def unlink(self) -> None:
        """Caller holds the short reference-check transaction; never fsync here."""
        self.verify()
        os.unlink(self.name, dir_fd=self.dirs[-1])

    def remove_empty_directory(self) -> None:
        """Remove only our held, empty UUID directory, in the cleanup interval."""
        with self.directories() as dirs:
            if any((os.fstat(a).st_dev, os.fstat(a).st_ino) !=
                   (os.fstat(b).st_dev, os.fstat(b).st_ino) for a, b in zip(dirs, self.dirs)):
                raise UploadError(UploadCode.HELD)
            if os.listdir(dirs[-1]):
                raise UploadError(UploadCode.HELD)
            os.rmdir(self.operation_id, dir_fd=dirs[-2])

    def absent(self) -> bool:
        try:
            with self.directories() as dirs:
                for name in ("part", "ready"):
                    try:
                        os.stat(name, dir_fd=dirs[-1], follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    return False
                # Unexpected children also prevent a positive cleanup proof.
                return not os.listdir(dirs[-1])
        except FileNotFoundError:
            return True

    def sync_absence(self) -> None:
        # The UUID directory was removed; sync its surviving parent and root.
        for fd in reversed(self.dirs[:-1]):
            os.fsync(fd)

    def close(self) -> None:
        # close(2) can release the number before reporting an error. Give up
        # every number first; retrying could close another thread's descriptor.
        fd, self.fd = self.fd, None
        dirs, self.dirs = self.dirs, []
        first_error: OSError | None = None
        for owned in ([fd] if fd is not None else []) + list(reversed(dirs)):
            try:
                os.close(owned)
            except OSError as error:
                if first_error is None:
                    first_error = error
        if first_error is not None:
            raise first_error
