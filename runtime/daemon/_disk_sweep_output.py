"""Reserved output leftovers; no whole-output removal or compression."""
from __future__ import annotations

import fnmatch
import json
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from runtime.daemon._disk_sweep_fs import (
    Retain, check, directory, identity, mounts, names, snapshot,
)

PURE = frozenset(('node_modules', '.venv', 'venv', 'go-mod', '__pycache__', '.pytest_cache'))
DB_COPY_SUFFIX = re.compile(r'\.(?:db|sqlite3?)(?:-(?:wal|shm))?(?:\.(?:bak|gz|bz2|xz|zst|zip|tar[^.]*))*$')
KEEP_SUFFIXES = frozenset(('.diff', '.patch', '.json', '.jsonl', '.log', '.md', '.txt',
                           '.db', '.sqlite', '.sqlite3', '.gz', '.png', '.jpg', '.jpeg',
                           '.gif', '.webp', '.svg', '.pdf', '.bmp', '.tif', '.tiff', '.ico',
                           '.avif', '.heic', '.html', '.htm', '.xml', '.csv', '.tsv',
                           '.out', '.stdout', '.stderr', '.receipt'))


def guarded(name: str) -> bool:
    return name == 'build' or fnmatch.fnmatchcase(name, 'pytest-of-*') or fnmatch.fnmatchcase(name, '*-verification-tmp*')


def protected(relative: str) -> bool:
    name = Path(relative).name.lower()
    return DB_COPY_SUFFIX.search(name) is not None or 'provenance' in name


def keep_class(tree: dict, deadline: float) -> bool:
    for relative, info in tree.items():
        check(deadline)
        if not relative or any(part in PURE for part in Path(relative).parts[:-1]):
            continue
        name = Path(relative).name.lower()
        if not stat.S_ISDIR(info.st_mode) and (Path(name).suffix in KEEP_SUFFIXES
                or any(word in name for word in ('report', 'receipt', 'manifest', 'diff', 'patch'))):
            return True
    return False


def output_snapshot(path: Path, root: Path, root_identity: tuple, deadline: float) -> dict:
    """A file or directory, on the task output's device, through literal parents."""
    with directory(root, deadline) as fd:
        if identity(os.fstat(fd)) != root_identity:
            raise Retain('output_root_changed')
    device = root_identity[0]
    boundaries = mounts(deadline)
    for base in (root.parent.parent, root.parent, root):
        with directory(base, deadline) as fd:
            if os.fstat(fd).st_dev != device or str(base) in boundaries:
                raise Retain('filesystem_boundary')
    # Check every intermediate component, including same-device bind mounts.
    for parent in (path.parent, *path.parent.parents):
        if parent == root.parent:
            break
        check(deadline)
        with directory(parent, deadline) as fd:
            if os.fstat(fd).st_dev != device or str(parent) in boundaries:
                raise Retain('filesystem_boundary')
    with directory(path.parent, deadline) as fd:
        # Root unlink needs parent write/search permission even when every
        # descendant can be removed. Refuse before entering the mutator.
        if not os.access('.', os.W_OK | os.X_OK, dir_fd=fd, effective_ids=True):
            raise Retain('output_parent_not_writable')
        info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
    if info.st_dev != device or str(path) in boundaries:
        raise Retain('filesystem_boundary')
    if stat.S_ISLNK(info.st_mode):
        raise Retain('output_symlink')
    if any(protected(part) for part in path.relative_to(root).parts):
        raise Retain('output_protected_evidence')
    if stat.S_ISREG(info.st_mode) and path.name.endswith('.qcow2'):
        return {'': info}
    if not stat.S_ISDIR(info.st_mode) or not (path.name in PURE or guarded(path.name)):
        raise Retain('output_match_changed')
    tree = snapshot(path, deadline)
    for relative, info in tree.items():
        check(deadline)
        name = Path(relative).name
        if stat.S_ISLNK(info.st_mode) and (name in PURE or guarded(name) or name.endswith('.qcow2')):
            raise Retain('output_symlink')
    if any(protected(relative) for relative in tree):
        raise Retain('output_protected_evidence')
    if guarded(path.name) and keep_class(tree, deadline):
        raise Retain('output_keep_class')
    return tree


def matches(root: Path, deadline: float) -> Iterator[dict]:
    """Walk no-follow; mixed containers expose only nested pure-cache matches."""
    with directory(root, deadline) as fd:
        root_identity = identity(os.fstat(fd))
    boundaries = mounts(deadline)
    for base in (root.parent.parent, root.parent, root):
        with directory(base, deadline) as fd:
            if os.fstat(fd).st_dev != root_identity[0] or str(base) in boundaries:
                raise Retain('filesystem_boundary')

    def walk(path: Path, pure_only: bool = False) -> Iterator[dict]:
        check(deadline)
        with directory(path, deadline) as fd:
            if os.fstat(fd).st_dev != root_identity[0] or str(path) in boundaries:
                raise Retain('filesystem_boundary')
            for name in names(fd, deadline):
                check(deadline)
                target = path / name
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if info.st_dev != root_identity[0] or str(target) in boundaries:
                    raise Retain('filesystem_boundary')
                named_dir = name in PURE or not pure_only and guarded(name)
                named_file = not pure_only and name.endswith('.qcow2')
                if stat.S_ISLNK(info.st_mode):
                    if named_dir or named_file:
                        yield dict(path=str(target), discovery_keep='output_symlink')
                    continue
                if stat.S_ISREG(info.st_mode):
                    if named_file:
                        yield dict(path=str(target))
                    continue
                if not stat.S_ISDIR(info.st_mode):
                    continue  # Unmatched evidence is neither opened nor removed.
                if named_dir:
                    if any(protected(part) for part in target.relative_to(root).parts):
                        yield dict(path=str(target), discovery_keep='output_protected_evidence')
                        continue
                    mixed = False
                    if guarded(name):
                        tree = snapshot(target, deadline)
                        if any(protected(relative) for relative in tree):
                            yield dict(path=str(target), discovery_keep='output_protected_evidence')
                            continue
                        mixed = keep_class(tree, deadline)
                    yield dict(path=str(target), **(dict(discovery_keep='output_keep_class') if mixed else {}))
                    if mixed:
                        yield from walk(target, True)
                else:
                    yield from walk(target, pure_only)

    for candidate in walk(root):
        candidate.update(output_root=str(root), output_identity=root_identity,
                         task_id=root.name, oldest=0)
        yield candidate


@contextmanager
def pruned_record(root: Path, root_identity: tuple, deadline: float) -> Iterator[int]:
    """Refuse an unsafe receipt before removal; retain its open append descriptor."""
    check(deadline)
    with directory(root, deadline) as parent:
        if identity(os.fstat(parent)) != root_identity:
            raise Retain('output_root_changed')
        try:
            fd = os.open('PRUNED.txt', os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                         0o600, dir_fd=parent)
        except OSError as exc:
            raise Retain('unsafe_pruned_record') from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_mode & stat.S_IWUSR:
                raise Retain('unsafe_pruned_record')
            yield fd
            if identity(os.stat('PRUNED.txt', dir_fd=parent, follow_symlinks=False)) != identity(info):
                raise Retain('pruned_record_changed')
        finally:
            os.close(fd)


def pruned(fd: int, removed: str, amount: int, deadline: float) -> None:
    """Append one bounded line to the already admitted receipt, preserving history."""
    line = (f'{datetime.now().astimezone().isoformat()}\t{amount}\t{json.dumps(removed)}\n').encode()
    check(deadline)
    if os.write(fd, line) != len(line):
        raise Retain('short_pruned_record')
    os.fsync(fd)
