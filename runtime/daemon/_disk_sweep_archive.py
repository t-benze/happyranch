"""Bounded verified dirty-worktree saves; never restores or removes worktrees."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import stat
import tarfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from runtime.daemon._disk_sweep_fs import Expired, Retain, check, directory, identity, mounts, names as fs_names, signature

ARCHIVE_CAP = 50_000_000


class _Sink:
    def __init__(self, stream: Any, budget: list[int], deadline: float) -> None:
        self.stream, self.budget, self.deadline = stream, budget, deadline
        self.digest = hashlib.sha256()
        self.size = 0

    def write(self, data: bytes) -> int:
        check(self.deadline)
        if len(data) > self.budget[0]:
            raise Retain('dirty_archive_over_cap')
        count = self.stream.write(data)
        if count != len(data):
            raise Retain('dirty_archive_short_write')
        self.budget[0] -= count
        self.size += count
        self.digest.update(data)
        return count


class _Reader:
    def __init__(self, stream: Any, deadline: float) -> None:
        self.stream, self.deadline = stream, deadline
        self.digest = hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        check(self.deadline)
        data = self.stream.read(min(size, 65536) if size >= 0 else 65536)
        self.digest.update(data)
        return data


def _copy(source: Any, dest: Any, deadline: float) -> str:
    digest = hashlib.sha256()
    while True:
        check(deadline)
        data = source.read(65536)
        if not data:
            return digest.hexdigest()
        digest.update(data)
        dest.write(data)


def _digest(source: Any, deadline: float) -> str:
    digest = hashlib.sha256()
    while True:
        check(deadline)
        data = source.read(65536)
        if not data:
            return digest.hexdigest()
        digest.update(data)


@contextmanager
def _regular(parent: int, name: str, deadline: float) -> Iterator[Any]:
    check(deadline)
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_mode & stat.S_IWUSR:
            raise Retain('dirty_archive_unsafe_file')
        yield stream
        if signature(os.fstat(stream.fileno())) != signature(info):
            raise Retain('dirty_archive_changed_during_read')


@contextmanager
def _temporary(parent: int, deadline: float) -> Iterator[Any]:
    """Anonymous raw backing, created fd-relative with no aliased ancestors."""
    check(deadline)
    name = f'raw-{time.time_ns()}'
    fd = os.open(name, os.O_RDWR | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    try:
        os.unlink(name, dir_fd=parent)
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, 'w+b') as stream:
        yield stream


@contextmanager
def output_root(workspace: Path, task: str, deadline: float) -> Iterator[tuple[Path, int]]:
    """Create only the literal output/task directories; never repair permissions."""
    path = workspace
    with directory(workspace, deadline) as fd:
        device = os.fstat(fd).st_dev
    for name in ('output', task):
        check(deadline)
        with directory(path, deadline) as fd:
            try:
                os.mkdir(name, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
        path /= name
        with directory(path, deadline) as fd:
            info = os.fstat(fd)
            if info.st_dev != device or str(path) in mounts(deadline) or not info.st_mode & stat.S_IWUSR:
                raise Retain('dirty_archive_unsafe_output')
    with directory(path, deadline) as fd:
        yield path, fd


def save(path: Path, workspace: Path, tree: dict, deadline: float, run_git: Callable) -> dict:
    """Read back compressed bytes, both patch sets and every tar payload before returning."""
    budget = [ARCHIVE_CAP]
    files, contents = {}, {}
    prefix = f'dirty-{time.time_ns()}'
    with output_root(workspace, path.name, deadline) as (root, output):
        stage_name = prefix + '-verification-tmp'
        os.mkdir(stage_name, 0o700, dir_fd=output)
        stage_path = root / stage_name
        with directory(stage_path, deadline) as fd:
            stage_identity = identity(os.fstat(fd))
        expired = False
        try:
            with directory(stage_path, deadline) as stage:
                # git diff HEAD can refresh even with GIT_OPTIONAL_LOCKS=0.
                # Preserve the actual index and generate every save from a copy.
                source_index = Path(os.fsdecode(run_git(path, deadline, 'rev-parse', '--path-format=absolute', '--git-path', 'index')).strip())
                copied_index = stage_path / 'source-index'
                with directory(source_index.parent, deadline) as parent, _regular(parent, source_index.name, deadline) as source:
                    fd = os.open('source-index', os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=stage)
                    with os.fdopen(fd, 'wb') as dest:
                        _copy(source, dest, deadline)
                tracked = run_git(path, deadline, 'ls-files', '--stage', '-z', index_file=copied_index).split(b'\0')
                if any(row.startswith(b'160000 ') for row in tracked):
                    raise Retain('dirty_archive_submodule')
                if any(not row.startswith(b'H ') for row in run_git(path, deadline, 'ls-files', '-v', '-z', index_file=copied_index).split(b'\0')[:-1]):
                    raise Retain('dirty_archive_index_flags')
                untracked = run_git(path, deadline, 'ls-files', '--others', '--exclude-standard', '-z', index_file=copied_index).split(b'\0')[:-1]
                names = [os.fsdecode(name) for name in untracked]
                if len(names) != len(set(names)) or any(not name or Path(name).is_absolute() or '..' in Path(name).parts
                                                     or name not in tree for name in names):
                    raise Retain('dirty_archive_unknown_untracked')
                def compressed(name: str, write: Callable) -> None:
                    fd = os.open(name, os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=stage)
                    with os.fdopen(fd, 'wb') as raw:
                        sink = _Sink(raw, budget, deadline)
                        with gzip.GzipFile(filename='', mode='wb', fileobj=sink, mtime=0) as zipped:
                            write(zipped)
                        raw.flush(); os.fsync(raw.fileno())
                        files[name] = dict(bytes=sink.size, sha256=sink.digest.hexdigest())

                patches = []
                for label, options in (('tracked', ()), ('staged', ('--cached',))):
                    check(deadline)
                    modified = run_git(path, deadline, 'diff', *options, '--name-only', '--no-renames', 'HEAD', '-z', index_file=copied_index).split(b'\0')[:-1]
                    if any(tree.get(os.fsdecode(name)) is not None and tree[os.fsdecode(name)].st_nlink > 1 for name in modified):
                        raise Retain('dirty_archive_shared_tracked')
                    name = prefix + f'-{label}.patch.gz'
                    # Anonymous raw backing never becomes a retained output artifact.
                    with _temporary(stage, deadline) as raw_patch:
                        run_git(path, deadline, 'diff', *options, '--binary', '--full-index', '--no-ext-diff',
                                '--no-textconv', '--no-renames', 'HEAD', '--', output_file=raw_patch, index_file=copied_index)
                        raw_patch.seek(0)
                        compressed(name, lambda zipped: _copy(raw_patch, zipped, deadline))
                    patches.append((name, modified))

                tar_name = prefix + '-untracked.tar.gz'
                def write_tar(zipped: Any) -> None:
                    with tarfile.open(fileobj=zipped, mode='w|', format=tarfile.PAX_FORMAT) as archive:
                        for name in names:
                            check(deadline)
                            target = path / name
                            expected = tree[name]
                            with directory(target.parent, deadline) as parent:
                                info = os.stat(target.name, dir_fd=parent, follow_symlinks=False)
                                if signature(info) != signature(expected):
                                    raise Retain('dirty_archive_source_changed')
                                member = tarfile.TarInfo(name)
                                member.mode, member.mtime = stat.S_IMODE(info.st_mode), info.st_mtime
                                if stat.S_ISLNK(info.st_mode):
                                    member.type = tarfile.SYMTYPE
                                    member.linkname = os.readlink(target.name, dir_fd=parent)
                                    archive.addfile(member)
                                    contents[name] = dict(link=member.linkname)
                                elif stat.S_ISREG(info.st_mode):
                                    fd = os.open(target.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                                    with os.fdopen(fd, 'rb') as source:
                                        if signature(os.fstat(source.fileno())) != signature(expected):
                                            raise Retain('dirty_archive_source_changed')
                                        reader = _Reader(source, deadline)
                                        member.size = info.st_size
                                        archive.addfile(member, reader)
                                        if signature(os.fstat(source.fileno())) != signature(expected):
                                            raise Retain('dirty_archive_source_changed')
                                        contents[name] = dict(sha256=reader.digest.hexdigest())
                                else:
                                    raise Retain('dirty_archive_untracked_type')
                compressed(tar_name, write_tar)
                for name, record in files.items():
                    with _regular(stage, name, deadline) as source:
                        if os.fstat(source.fileno()).st_size != record['bytes'] or not record['bytes'] or _digest(source, deadline) != record['sha256']:
                            raise Retain('dirty_archive_digest_mismatch')
                index = stage_path / 'index'
                for name, modified in patches:
                    with _regular(stage, name, deadline) as source, _temporary(stage, deadline) as raw_patch:
                        with gzip.GzipFile(fileobj=source, mode='rb') as zipped:
                            _copy(zipped, raw_patch, deadline)
                        size = raw_patch.tell()
                        if bool(size) != bool(modified):
                            raise Retain('dirty_archive_patch_set_mismatch')
                        if not size:
                            continue
                        raw_patch.seek(0)
                        records = run_git(path, deadline, 'apply', '--numstat', '-z', input_file=raw_patch).split(b'\0')[:-1]
                        if [record.split(b'\t', 2)[-1] for record in records] != modified:
                            raise Retain('dirty_archive_patch_set_mismatch')
                        run_git(path, deadline, 'read-tree', 'HEAD', index_file=index)
                        raw_patch.seek(0)
                        run_git(path, deadline, 'apply', '--check', '--cached', input_file=raw_patch, index_file=index)
                with _regular(stage, tar_name, deadline) as source, gzip.GzipFile(fileobj=source, mode='rb') as zipped, tarfile.open(fileobj=zipped, mode='r|') as archive:
                    members = []
                    for member in archive:
                        check(deadline)
                        members.append(member.name)
                        record = contents.get(member.name)
                        if record is None:
                            raise Retain('dirty_archive_tar_set_mismatch')
                        if member.issym():
                            if record != dict(link=member.linkname):
                                raise Retain('dirty_archive_tar_payload_mismatch')
                        elif member.isfile():
                            stream = archive.extractfile(member)
                            if stream is None or record != dict(sha256=_digest(stream, deadline)):
                                raise Retain('dirty_archive_tar_payload_mismatch')
                        else:
                            raise Retain('dirty_archive_tar_type_mismatch')
                    if members != names:
                        raise Retain('dirty_archive_tar_set_mismatch')
                    _digest(zipped, deadline)  # Consume gzip footer/CRC after tar EOF.
                receipt = dict(head=run_git(path, deadline, 'rev-parse', 'HEAD').decode().strip(),
                               branch=run_git(path, deadline, 'symbolic-ref', '--quiet', 'HEAD').decode().strip()
                               if run_git(path, deadline, 'rev-parse', '--abbrev-ref', 'HEAD').strip() != b'HEAD' else None,
                               files=files.copy(), untracked_count=len(names), verified=True)
                receipt_name = prefix + '-receipt.json'
                raw_receipt = (json.dumps(receipt, sort_keys=True) + '\n').encode()
                if len(raw_receipt) > budget[0]:
                    raise Retain('dirty_archive_over_cap')
                fd = os.open(receipt_name, os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=stage)
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(raw_receipt); stream.flush(); os.fsync(stream.fileno())
                files[receipt_name] = dict(bytes=len(raw_receipt), sha256=hashlib.sha256(raw_receipt).hexdigest())
                with _regular(stage, receipt_name, deadline) as source:
                    if _digest(source, deadline) != files[receipt_name]['sha256']:
                        raise Retain('dirty_archive_digest_mismatch')
                # Publish only independently read-back saves, never overwrite a prior night.
                for name in files:
                    check(deadline)
                    os.link(name, name, src_dir_fd=stage, dst_dir_fd=output, follow_symlinks=False)
                    os.unlink(name, dir_fd=stage)
                os.fsync(output)
                return dict(files={str(root / name): value for name, value in files.items()},
                            bytes=sum(value['bytes'] for value in files.values()),
                            untracked=names, modified=[os.fsdecode(name) for name in sorted(set(n for _, rows in patches for n in rows))],
                            verified=True, patch_check='scratch index against HEAD')
        except Expired:
            expired = True
            raise
        except Retain as exc:
            if str(exc).startswith('dirty_archive_'):
                raise
            # Git apply diagnostics can contain patch context. Never publish it.
            raise Retain('dirty_archive_verify_failed:' + str(exc).split(':', 1)[0]) from exc
        except Exception as exc:
            raise Retain('dirty_archive_verify_failed:' + type(exc).__name__) from exc
        finally:
            # Only this invocation's exclusive scratch subtree; expiry leaves it unknown.
            if not expired and time.monotonic() < deadline:
                try:
                    with directory(stage_path, deadline) as stage:
                        if identity(os.fstat(stage)) != stage_identity:
                            raise Retain('dirty_archive_scratch_changed')
                        for name in fs_names(stage, deadline):
                            check(deadline)
                            info = os.stat(name, dir_fd=stage, follow_symlinks=False)
                            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                                raise Retain('dirty_archive_scratch_changed')
                            os.unlink(name, dir_fd=stage)
                    check(deadline)
                    if identity(os.stat(stage_name, dir_fd=output, follow_symlinks=False)) != stage_identity:
                        raise Retain('dirty_archive_scratch_changed')
                    os.rmdir(stage_name, dir_fd=output)
                except Expired:
                    raise
                except (OSError, Retain) as exc:
                    raise Retain('dirty_archive_scratch_cleanup_failed') from exc


def verify_saved(record: dict, deadline: float) -> None:
    """Fresh final archive identity/content check at each destructive boundary."""
    if not record.get('verified') or not record.get('files') or record['bytes'] > ARCHIVE_CAP:
        raise Retain('dirty_archive_verify_failed')
    try:
        for name, expected in record['files'].items():
            path = Path(name)
            with directory(path.parent, deadline) as parent, _regular(parent, path.name, deadline) as source:
                if (os.fstat(source.fileno()).st_size != expected['bytes'] or not expected['bytes']
                        or _digest(source, deadline) != expected['sha256']):
                    raise Retain('dirty_archive_digest_mismatch')
    except OSError as exc:
        raise Retain('dirty_archive_verify_failed:' + type(exc).__name__) from exc
