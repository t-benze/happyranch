"""Bounded native attachment reads and owned, durable Save publication.

No GTK, JavaScript, daemon imports, unbounded reads or file-sized queues. The
reader is shared with the later player; it never caches slices between calls.
"""
from __future__ import annotations

import ctypes
import errno
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import sys
import threading
import time
from types import ModuleType
import unicodedata

CHUNK = 2097152
HEADER_TIMEOUT = 120
BUSY_ATTEMPTS = 4
BUSY_SECONDS = 15
_slots = ModuleType("_happyranch_attachment_reads")
_slots.reads = threading.BoundedSemaphore(4)
_slots = sys.modules.setdefault(_slots.__name__, _slots)
_path = re.compile(r"/api/v1/orgs/[A-Za-z0-9_-]+/threads/[A-Za-z0-9_-]+/attachments/[A-Za-z0-9_-]+")
_etag = re.compile(r'"sha256-([a-f0-9]{64})"')


class AttachmentError(Exception):
    """Closed codes only. Never forward an upstream message or a local path."""


def attachment_path(value: object) -> str:
    if type(value) is not str or len(value) > 1024 or not _path.fullmatch(value):
        raise AttachmentError("invalidRequest")
    return value


def safe_name(value: str) -> str:
    value = "".join("_" if c in "/\\" or unicodedata.category(c).startswith("C") else c for c in value)
    value = value.strip().strip(".")
    while len(value.encode("utf-8")) > 200:
        value = value[:-1]
    return value or "download"


class RangeReader:
    """One pinned source; sequential calls may use arbitrary offsets.

    current() and owner_lock fence the selected target/document, including the
    first socket write. cancel() interrupts headers/body without waiting for a
    read lock. Callers retain at most one returned bytearray and release it
    before requesting another slice. Four slots are shared across module reloads.
    """

    def __init__(self, target: object, path: str, *, current: object,
                 owner_lock: object, expected: tuple[int, str] | None = None) -> None:
        if expected is not None and (type(expected) is not tuple or len(expected) != 2
                or type(expected[0]) is not int or not 0 <= expected[0] <= 1000000000
                or type(expected[1]) is not str or not _etag.fullmatch(expected[1])):
            raise AttachmentError("invalidRequest")
        self.expected = expected
        self.target, self.path = target, attachment_path(path) + "?agent=founder"
        self.current, self.owner_lock = current, owner_lock
        self.epoch = target._epoch
        self.endpoint = getattr(target, "port", None)
        self.session = getattr(target, "session", None)
        self.publishing = False
        self.stop = threading.Event()
        self.reason = "cancelled"
        self.total: int | None = None
        self.etag: str | None = None
        self._read_lock = threading.Lock()
        self._connection = self._response = None

    def check(self) -> None:
        if self.stop.is_set():
            raise AttachmentError(self.reason)
        if (self.target._epoch is not self.epoch or self.epoch.is_set()
                or getattr(self.target, "port", None) != self.endpoint
                or getattr(self.target, "session", None) is not self.session):
            raise AttachmentError("targetChanged")
        if not self.current():
            raise AttachmentError("ownerChanged")

    def cancel(self, reason: str = "cancelled") -> None:
        if reason not in {"cancelled", "targetChanged", "documentChanged", "appClosed"}:
            raise ValueError("invalid cancellation reason")
        with self.owner_lock:
            if self.publishing:
                return
            if not self.stop.is_set():
                self.reason = reason
            self.stop.set()
        # The worker watcher interrupts sockets; GTK only changes state.

    def begin_publish(self) -> None:
        # Only state is changed here. No disk/network operation holds this lock.
        with self.owner_lock:
            self.check()
            self.publishing = True

    def _interrupt(self) -> None:
        connection, response = self._connection, self._response
        stream = (getattr(response, "socket", None)
                  or getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
                  or getattr(connection, "sock", None))
        if stream is not None:
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if connection is not None and callable(getattr(connection, "cancel", None)):
            connection.cancel()

    def read(self, offset: int, size: int = CHUNK) -> bytearray:
        if type(offset) is not int or not 0 <= offset <= 1000000000 or type(size) is not int or not 1 <= size <= CHUNK:
            raise AttachmentError("invalidRequest")
        return self._read(offset, size, empty=False)

    def read_empty(self) -> bytearray:
        """Explicit known-empty request: authenticated GET, no Range or HEAD.

        A 416 is never retried. Callers use attachment list size only to choose
        this request; the server must independently confirm 200/zero/strong ETag.
        """
        return self._read(0, 0, empty=True)

    def _read(self, offset: int, size: int, *, empty: bool) -> bytearray:
        if not self._read_lock.acquire(blocking=False):
            raise AttachmentError("busy")
        began = time.monotonic()
        try:
            for attempt in range(BUSY_ATTEMPTS):
                self.check()
                if not _slots.reads.acquire(blocking=False):
                    raise AttachmentError("busy")
                try:
                    return self._once(offset, size, empty, busy_deadline=began + BUSY_SECONDS if attempt else None)
                except AttachmentError as error:
                    if str(error) != "busy" or attempt + 1 == BUSY_ATTEMPTS:
                        raise
                finally:
                    _slots.reads.release()
                # No stream or native read slot is held across a busy backoff.
                if time.monotonic() - began + 1 > BUSY_SECONDS:
                    raise AttachmentError("busy")
                self.stop.wait(1)
            raise AttachmentError("busy")
        finally:
            self._read_lock.release()

    def _once(self, offset: int, size: int, empty: bool, *, busy_deadline: float | None = None) -> bytearray:
        done = threading.Event()
        deadline = time.monotonic() + HEADER_TIMEOUT
        if busy_deadline is not None:
            deadline = min(deadline, busy_deadline)
        connection = response = None
        attempt_stop = threading.Event()

        def check_attempt() -> None:
            self.check()
            if time.monotonic() >= deadline:
                raise AttachmentError("busy" if busy_deadline is not None else "connectionLost")

        def watch() -> None:
            while not done.wait(0.02):
                try:
                    check_attempt()
                except AttachmentError:
                    attempt_stop.set()
                    # Keep watching: a blocked bootstrap/dial may not have a
                    # socket yet. Its later send/connect fence also checks time.
                    self._interrupt()

        watcher = threading.Thread(target=watch, name="attachment-read-cancel", daemon=True)
        watcher.start()
        try:
            check_attempt()
            self.target.bootstrap(attempt_stop, deadline=deadline)
            check_attempt()
            connection = self._connection = self.target.connection()
            connection.before_connect = connection.before_send = check_attempt
            check_attempt()
            headers = {} if empty else {"Range": f"bytes={offset}-{offset + size - 1}"}
            if self.etag is not None:
                headers["If-Range"] = self.etag
            elif self.expected is not None:
                headers["If-Range"] = self.expected[1]
            response = self._response = self.target.send(connection, "GET", self.path, headers, b"",
                                                        header_timeout=max(0.001, deadline - time.monotonic()), deadline=deadline)
            check_attempt()
            pairs = response.getheaders()
            head = {k.lower(): v for k, v in pairs}
            if len(head) != len(pairs):
                raise AttachmentError("invalidResponse")
            if response.status not in (200, 206):
                self._failure(response, head)
            tag = head.get("etag", "")
            if (not _etag.fullmatch(tag) or head.get("content-encoding", "identity") != "identity"
                    or "transfer-encoding" in head):
                raise AttachmentError("invalidResponse")
            if empty:
                if response.status != 200 or head.get("content-length") != "0" or "content-range" in head:
                    raise AttachmentError("invalidResponse")
                total, length = 0, 0
            else:
                match = re.fullmatch(r"bytes ([0-9]{1,10})-([0-9]{1,10})/([0-9]{1,10})", head.get("content-range", ""))
                if response.status != 206 or match is None:
                    raise AttachmentError("invalidResponse")
                start, end, total = map(int, match.groups())
                if (not 0 < total <= 1000000000 or start != offset or start >= total
                        or end != min(offset + size - 1, total - 1)):
                    raise AttachmentError("invalidResponse")
                length = end - start + 1
                if head.get("content-length") != str(length):
                    raise AttachmentError("invalidResponse")
            if self.etag is not None and (tag != self.etag or total != self.total):
                raise AttachmentError("sourceChanged")
            if self.expected is not None and (total, tag) != self.expected:
                raise AttachmentError("sourceChanged")
            data = bytearray()
            # Local responses have a declared length, identity encoding and
            # Connection: close. Read their raw body to EOF to catch extra bytes
            # too; HTTPResponse.read would silently hide a false short length.
            local = isinstance(response, http.client.HTTPResponse)
            while local or len(data) < length:
                check_attempt()
                chunk = (response.fp.read1(min(65536, length + 1 - len(data))) if local
                         else response.read1(min(65536, length + 1 - len(data))))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > length:
                    raise AttachmentError("invalidResponse")
            if len(data) != length:
                raise AttachmentError("incompleteBody")
            if not local:
                response.verify_attachment_end()
            check_attempt()
            # Identity is fixed only by a fully validated first response.
            self.total, self.etag = total, tag
            return data
        except AttachmentError:
            check_attempt()
            raise
        except Exception:
            check_attempt()
            if busy_deadline is not None and time.monotonic() >= busy_deadline:
                raise AttachmentError("busy") from None
            raise AttachmentError("connectionLost") from None
        finally:
            done.set()
            if response is not None:
                response.close()
            if connection is not None:
                connection.close()
            self._connection = self._response = None
            watcher.join(0.1)

    @staticmethod
    def _failure(response: object, head: dict) -> None:
        status = response.status
        codes = {401: "authenticationRequired", 403: "accessDenied", 404: "notFound", 416: "rangeNotSatisfiable"}
        if status in codes:
            raise AttachmentError(codes[status])
        if status in (429, 503, 502):
            body = bytearray()
            while len(body) <= 16384:
                part = response.read1(min(4096, 16385 - len(body)))
                if not part:
                    break
                body.extend(part)
            try:
                item = json.loads(body) if len(body) <= 16384 else None
                code = item.get("error") or item.get("detail", {}).get("code") if type(item) is dict else None
                if type(code) is dict:
                    code = code.get("code")
            except (ValueError, TypeError, AttributeError):
                code = None
            if status == 502 and code == "attachment_response_too_large":
                raise AttachmentError("connectionUnsuitable")
            if ((status == 429 and code == "attachment_stream_busy" and head.get("retry-after") == "1")
                    or status == 503 and code == "attachment_reads_busy"):
                raise AttachmentError("busy")
        raise AttachmentError("invalidResponse")


def file_identity(info: os.stat_result) -> tuple:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns


def destination_identity(path: str, *, directory: int | None = None) -> tuple | None:
    try:
        info = os.stat(path, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise AttachmentError("destinationChanged")
    return file_identity(info)


class DestinationSnapshot:
    """Worker-owned folder handle; no file is created until consent is settled."""

    def __init__(self, destination: str) -> None:
        path = Path(destination)
        if not path.is_absolute() or path.name in ("", ".", ".."):
            raise AttachmentError("invalidRequest")
        # Follow the chosen folder once, including a linked Downloads folder.
        # Never resolve the final name; retain this folder across moves/renames.
        self.directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        self.name = path.name
        try:
            self.consent = destination_identity(self.name, directory=self.directory)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        os.close(self.directory)


def rename_entry(directory: int, source: str, destination: str, flags: int) -> None:
    """Linux atomic NOREPLACE (1) or EXCHANGE (2), without an overwrite fallback."""
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOSYS, "rename unavailable")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(directory, os.fsencode(source), directory, os.fsencode(destination), flags):
        raise OSError(ctypes.get_errno(), "rename failed")


class OwnedPartial:
    """Move first, verify at the moved name, and preserve uncertain entries."""

    def __init__(self, destination: str, consent: tuple | None, *, snapshot: DestinationSnapshot | None = None) -> None:
        path = Path(destination)
        if not path.is_absolute() or path.name in ("", ".", ".."):
            raise AttachmentError("invalidRequest")
        directory = (os.dup(snapshot.directory) if snapshot is not None else
                     os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC))
        self.fd = None
        try:
            self.directory, self.name, self.consent = directory, snapshot.name if snapshot is not None else path.name, consent
            self.partial = self.fresh()
            self.fd = os.open(self.partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                              0o600, dir_fd=directory)
            info = os.fstat(self.fd)
            self.identity = info.st_dev, info.st_ino
            self.completed = None
            self.published = False
            self.pending = True
            self.preserve = False
        except BaseException:
            try:
                if self.fd is not None:
                    os.close(self.fd)
            finally:
                os.close(directory)
            raise

    @staticmethod
    def fresh() -> str:
        return ".happyranch-save-" + secrets.token_hex(16) + ".part"

    def info(self, name: str) -> os.stat_result:
        return os.stat(name, dir_fd=self.directory, follow_symlinks=False)

    def ours(self, name: str) -> bool:
        info = self.info(name)
        actual = file_identity(info) if self.completed is not None else (info.st_dev, info.st_ino)
        return actual == (self.completed or self.identity) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1

    def edited(self, name: str) -> bool:
        info = self.info(name)
        return (self.completed is not None and (info.st_dev, info.st_ino) == self.identity
                and (file_identity(info) != self.completed or info.st_nlink != 1))

    def dispose(self, name: str, identity: tuple) -> None:
        quarantine = self.fresh()
        try:
            rename_entry(self.directory, name, quarantine, 1)
        except FileNotFoundError:
            return
        if self.published and name == self.partial and not self.ours(self.name):
            # Do not discard the displaced file after a competing final edit.
            # The atomic move already happened; retain both surviving entries.
            self.preserve = True
            raise AttachmentError("saveUncertain")
        info = self.info(quarantine)
        actual = (info.st_dev, info.st_ino) if len(identity) == 2 else file_identity(info)
        if actual != identity or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            try:
                rename_entry(self.directory, quarantine, name, 1)
            except OSError:
                pass  # Both entries survive; never overwrite an occupied name.
            raise AttachmentError("cleanupUncertain")
        os.unlink(quarantine, dir_fd=self.directory)

    def probe(self) -> None:
        # Test BOTH rename operations with this Save's own empty siblings,
        # before its first GET. Probe cleanup uses the same move/verify helper.
        names = [self.fresh(), self.fresh()]
        identities = []
        try:
            for name in names:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600, dir_fd=self.directory)
                try:
                    identities.append(file_identity(os.fstat(fd)))
                finally:
                    os.close(fd)
            moved = self.fresh()
            rename_entry(self.directory, names[0], moved, 1)
            names[0] = moved
            if file_identity(self.info(moved)) != identities[0]:
                raise AttachmentError("cleanupUncertain")
            try:
                rename_entry(self.directory, names[0], names[1], 1)
            except FileExistsError:
                pass
            else:
                raise AttachmentError("filesystemUnsupported")
            rename_entry(self.directory, names[0], names[1], 2)
            identities.reverse()
            if any(file_identity(self.info(name)) != identity for name, identity in zip(names, identities)):
                raise AttachmentError("cleanupUncertain")
        except OSError as error:
            if error.errno in {errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP}:
                raise AttachmentError("filesystemUnsupported") from None
            raise
        finally:
            uncertain = False
            for name, identity in zip(names, identities):
                try:
                    self.dispose(name, identity)
                except (OSError, AttachmentError):
                    uncertain = True
            # Preserve an earlier unsupported/error result while reporting
            # cleanup uncertainty if the probe itself otherwise succeeded.
            if uncertain and sys.exc_info()[0] is None:
                raise AttachmentError("cleanupUncertain")

    def publish(self) -> None:
        try:
            if self.edited(self.partial):
                self.preserve = True
                raise AttachmentError("saveUncertain")
        except FileNotFoundError:
            raise AttachmentError("destinationChanged") from None
        try:
            rename_entry(self.directory, self.partial, self.name, 1 if self.consent is None else 2)
        except (FileExistsError, FileNotFoundError):
            raise AttachmentError("destinationChanged") from None
        self.pending = False
        self.published = True  # A mutation happened; failures now need disk reconciliation.
        try:
            if self.edited(self.name):
                self.preserve = True
                raise AttachmentError("saveUncertain")
            final_ours = self.ours(self.name)
            displaced = file_identity(self.info(self.partial)) if self.consent is not None else None
            if final_ours and displaced == self.consent:
                if displaced is not None:
                    if not self.ours(self.name):
                        self.preserve = True
                        raise AttachmentError("saveUncertain")
                    self.dispose(self.partial, displaced)
                os.fsync(self.directory)
                # Disposal/fsync may have stalled while another writer changed
                # the final entry. Saved requires the completed state as well.
                if not self.ours(self.name):
                    raise AttachmentError("saveUncertain")
                return
            if self.edited(self.name):
                self.preserve = True
                raise AttachmentError("saveUncertain")
            if self.consent is None:
                # A foreign source was moved to the previously free name.
                # Return it without replacing anything subsequently created.
                rename_entry(self.directory, self.name, self.partial, 1)
                self.preserve = True
                raise AttachmentError("destinationChanged")
            # Exchange never destroys either entry, even if a third writer
            # replaces one of them during rollback. Verify BOTH rollback sides.
            rename_entry(self.directory, self.partial, self.name, 2)
            if self.ours(self.partial) and file_identity(self.info(self.name)) == displaced:
                self.pending = True
                self.published = False
                os.fsync(self.directory)
                raise AttachmentError("destinationChanged")
            self.preserve = True
            raise AttachmentError("saveUncertain")
        except AttachmentError:
            raise
        except OSError:
            self.preserve = True
            raise AttachmentError("saveUncertain") from None

    def close(self) -> None:
        try:
            if self.pending and not self.preserve:
                try:
                    self.dispose(self.partial, self.completed or self.identity)
                except AttachmentError:
                    if self.completed is not None:
                        raise AttachmentError("saveUncertain") from None
                    raise
                os.fsync(self.directory)
        finally:
            try:
                os.close(self.fd)
            finally:
                os.close(self.directory)


def save(reader: RangeReader, destination: str, consent: tuple | None, *, empty: bool,
         progress: object, snapshot: DestinationSnapshot | None = None) -> dict:
    """Worker entry point. One validated slice is written before the next GET."""
    partial = None
    count = 0
    digest = hashlib.sha256()
    try:
        reader.check()
        partial = OwnedPartial(destination, consent, snapshot=snapshot)
        partial.probe()
        while reader.total is None or count < reader.total:
            data = reader.read_empty() if empty else reader.read(count)
            digest.update(data)
            view = memoryview(data)
            while view:
                reader.check()
                written = os.write(partial.fd, view)
                if written <= 0:
                    raise OSError(errno.EIO, "write failed")
                count += written
                view = view[written:]
            del view, data
            progress(count, reader.total)
        completed = file_identity(os.fstat(partial.fd))
        if (count != reader.total or completed[3] != count
                or reader.etag != '"sha256-' + digest.hexdigest() + '"'):
            raise AttachmentError("sourceChanged")
        # Freeze ownership once writes/count/hash are complete, including on a
        # failing fsync. An editor's later bytes may never be cleaned as ours.
        partial.completed = completed
        os.fsync(partial.fd)
        synced = file_identity(os.fstat(partial.fd))
        if synced != completed:
            partial.preserve = True
            raise AttachmentError("saveUncertain")
        partial.completed = synced
        reader.begin_publish()
        partial.publish()
        result = {"result": "saved", "code": None, "bytes": count, "total": reader.total}
    except AttachmentError as error:
        result = {"result": "cancelled" if str(error) == "cancelled" else "failed",
                "code": str(error), "bytes": count, "total": reader.total}
    except OSError as error:
        result = {"result": "failed", "code": ("saveUncertain" if partial is not None and partial.published else
                  "diskFull" if error.errno == errno.ENOSPC else "saveFailed"),
                "bytes": count, "total": reader.total}
    except Exception:
        result = {"result": "failed", "code": "saveUncertain" if partial is not None and partial.published else "saveFailed",
                  "bytes": count, "total": reader.total}
    finally:
        if partial is not None:
            try:
                partial.close()
            except (OSError, AttachmentError) as error:
                if result.get("code") not in {"filesystemUnsupported", "saveUncertain"}:
                    result = {"result": "failed", "code": "saveUncertain" if str(error) == "saveUncertain" else "cleanupUncertain",
                              "bytes": count, "total": reader.total}
    return result
