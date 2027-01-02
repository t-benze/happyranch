"""Early V4, C1–3 and P6. Real store and custody under controlled native exclusion."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import pytest

from runtime.remote_access import installer, source_inventory as inventory, source_provision, source_record
from runtime.remote_access.installer import InstallerError
from runtime.remote_access.source_ownership import _SourceStore
from runtime.remote_access.source_record import ANCHOR, NAME, Conflict
from scripts.test_source_provision import (FILES, _native, _snapshot, claimed, composition,
                                           fenced, host, isolated, metadata, put, status)


class Native:
    """Model PID 1, the watcher and its protected storage, never retirement decisions."""

    def __init__(self, v: Any, path: Path) -> None:
        self.path = path
        path.mkdir()
        self.claim = v.intent
        self.observed: dict[str, Any] = {}
        self.inhibited = (*inventory.INERT, *inventory.MANAGED)
        self.failed = True
        self.gate = threading.Lock()
        self.holders: set[int] = set()
        self.writers: set[int] = set()
        self._append('watch', os.urandom(16).hex())

    def _append(self, name: str, data: str) -> None:
        with (self.path / name).open('a') as stream:
            stream.write(data + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        fd = os.open(self.path, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def start(self, unit: str) -> bool:
        with (self.path / unit).open('a') as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            self._append('starts', unit)
            return True

    @contextmanager
    def hold(self, *, withdraw: bool) -> Iterator[Native]:
        tid = threading.get_ident()
        if withdraw:
            with self.gate:
                if self.failed and not (self.path / 'veto').exists():
                    self._append('veto', 'failed-setup')
        else:
            self.writers.add(tid)
        self.holders.add(tid)
        pins = []
        try:
            for unit in self.inhibited:
                pin = (self.path / unit).open('a')
                pins.append(pin)
                fcntl.flock(pin, fcntl.LOCK_SH | fcntl.LOCK_NB)
            yield self
        finally:
            for pin in pins:
                pin.close()
            self.holders.discard(tid)
            self.writers.discard(tid)

    def observe(self) -> Any:
        if threading.get_ident() not in self.holders:
            raise OSError('synthetic control lost')
        entries = (self.path / 'watch').read_text().splitlines()
        fence = self.path / 'veto'
        history = self.path / 'starts'
        facts = source_provision._Watch(
            claim=self.claim, epoch=entries[0], checkpoint=entries[-1] if len(entries) > 1 else '',
            mode=fence.read_text().strip() if fence.exists() else 'forward',
            inhibited=self.inhibited, writers=tuple(self.writers),
            starts=tuple(history.read_text().splitlines()) if history.exists() else (),
            authority=(), trust=(), sidecar=(), persistent=(), gaps=(), jobs=(), restarts=(),
            processes=(), cgroups=(), holders=(), sockets=(), transports=())
        return replace(facts, **self.observed)

    @contextmanager
    def effect(self) -> Iterator[Any]:
        with self.gate:
            yield self.observe()

    def advance(self, previous: str, current: str) -> None:
        with (self.path / 'watch').open() as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self.observe().checkpoint != previous:
                raise OSError
            self._append('watch', current)


@pytest.fixture
def monitored(claimed: Any, tmp_path: Path) -> Any:
    v = claimed
    v.control = Native(v, tmp_path / 'watcher')
    v.new = lambda: _SourceStore(root=v.root, root_owner=v.io.root_owner, owner=v.control)
    return v


def journal(v: Any) -> dict:
    data = (v.state / NAME).read_bytes()
    assert len(data) <= 4096
    assert (v.state / ANCHOR).read_bytes() == hashlib.sha256(data).hexdigest().encode()
    leaked = v.source.read_bytes() in data
    assert not leaked
    return json.loads(data)


def test_exact_retirement(monitored: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = monitored
    audit = v.state / 'home-audit.jsonl'
    put(audit, b'protected\n', 0o600)
    before = metadata(v.source.parent), audit.stat(), hashlib.sha256(v.source.read_bytes()).digest()
    with isolated(v, monkeypatch):
        stage = v.new().stage(v.intent, v.verify)
        original = journal(v)
        assert original['format'] == 'source-stage@2'
        assert v.new().readback(v.intent, v.verify) == stage
        synced: list[int] = []
        removed: list[str] = []
        unlink, sync = os.unlink, os.fsync

        def remove(name: str, *, dir_fd: int) -> None:
            assert os.path.samestat(os.fstat(dir_fd), v.dest.stat())
            assert not v.control.start('happyranch-release-verifier.socket')
            with pytest.raises(BlockingIOError):
                v.store().claim(v.other, lambda: v.other)
            with pytest.raises(InstallerError, match='^source ownership uncertain$'):
                with v.io._release_operation():
                    pytest.fail('competing packaged admission')
            current = journal(v)
            assert current['members'] == original['members'] and current['claim'] == original['claim']
            assert current['phase'] == 'removing' and current['removed'] == len(removed)
            assert synced == list(range(1, len(removed) + 1))
            assert name == FILES[-len(removed)-1]
            for path in (v.state, v.state.parent):
                fd = os.open(path, os.O_DIRECTORY)
                try:
                    with pytest.raises(BlockingIOError):
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)
            unlink(name, dir_fd=dir_fd)
            removed.append(name)

        def flush(fd: int) -> None:
            sync(fd)
            if os.path.samestat(os.fstat(fd), v.dest.stat()) and removed and len(synced) < len(removed):
                synced.append(len(removed))

        with monkeypatch.context() as patch:
            patch.setattr(os, 'unlink', remove)
            patch.setattr(os, 'fsync', flush)
            v.new().withdraw()
        assert removed == list(reversed(FILES)) and synced == [1, 2, 3, 4]
        assert list(v.dest.iterdir()) == [] and status(v) == 'free-matching'
        assert journal(v)['phase'] == 'retired' and journal(v)['removed'] == 4
        assert before == (metadata(v.source.parent), audit.stat(), hashlib.sha256(v.source.read_bytes()).digest())
        assert audit.read_bytes() == b'protected\n'
        clean = _snapshot(v)
        v.new().withdraw()
        assert _snapshot(v) == clean
        with pytest.raises(Conflict):
            v.store().claim(v.intent, v.verify)
        v.store().claim(v.other, lambda: v.other)
        successor = _snapshot(v)
        with pytest.raises(Conflict, match='partial_cleanup'):
            v.new().withdraw()
        assert _snapshot(v) == successor
    assert not v.control.holders


@pytest.mark.parametrize('fault', ['absent', 'legacy', 'unauthorized', 'wrong-generation', 'epoch', 'gap', 'lost-history', 'checkpoint',
                                   'prior-start', 'authority', 'trust', 'sidecar', 'persistent', 'socket-start',
                                   'writers', 'jobs', 'restarts', 'processes', 'cgroups', 'holders', 'sockets',
                                   'transports', 'timer', 'queued', 'uid', 'missing', 'member', 'parent',
                                   'record', 'witness', 'torn', 'pending', 'extra'])
def test_never_serving_proof(monitored: Any, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    v = monitored
    native = v.control
    with isolated(v, monkeypatch):
        store = v.store() if fault == 'legacy' else v.new()
        stage = store.stage(v.intent, v.verify)
        if fault == 'legacy':
            assert journal(v)['format'] == 'source-stage@1'
            assert v.store().readback(v.intent, v.verify) == stage
        elif fault == 'unauthorized':
            native.failed = False
        elif fault == 'wrong-generation':
            native.claim = replace(v.intent, generation=2)
        elif fault == 'epoch':
            native.observed['epoch'] = '0' * 32
        elif fault == 'lost-history':
            (native.path / 'watch').unlink()
        elif fault == 'checkpoint':
            native._append('watch', '0' * 64)
        elif fault == 'gap':
            native.observed['gaps'] = (1,)
        elif fault == 'prior-start':
            assert native.start('happyranch-connector.service')
        elif fault == 'socket-start':
            native.inhibited = tuple(unit for unit in native.inhibited if not unit.endswith('.socket'))
        elif fault in ('timer', 'queued'):
            def query(*args: str) -> str:
                if 'show' in args and args[-1].endswith('.timer') and fault == 'timer':
                    return _native(*args).replace('inactive', 'active')
                if 'list-jobs' in args and fault == 'queued':
                    return '4 happyranch-connector.service start waiting'
                return _native(*args)
            monkeypatch.setattr(inventory, '_query', query)
        elif fault == 'uid':
            put(v.root / 'proc/2/status', b'Uid:\t810 810 810 810\n')
        elif fault == 'missing':
            (v.dest / FILES[-1]).unlink()
        elif fault in ('member', 'record', 'witness'):
            path = {'member': v.dest / FILES[0], 'record': v.state / NAME, 'witness': v.state / ANCHOR}[fault]
            data, mode = path.read_bytes(), path.stat().st_mode
            path.unlink()
            put(path, data, mode & 0o777)
        elif fault == 'parent':
            old = v.dest.with_name('previous')
            v.dest.rename(old)
            v.dest.mkdir(mode=0o755)
            for name in FILES:
                (old / name).rename(v.dest / name)
        elif fault == 'torn':
            put(v.state / ANCHOR, b'0' * 64, 0o600)
        elif fault == 'pending':
            put(v.state / ('.' + NAME + '.pending'), b'pending', 0o600)
        elif fault == 'extra':
            put(v.dest / 'other', b'unowned')
        elif fault != 'absent':
            native.observed[fault] = (1,)
        before = _snapshot(v)
        with pytest.raises(Conflict, match='^partial_cleanup: [a-z ._-]+$') as error:
            (v.store() if fault == 'absent' else v.new()).withdraw()
        assert v.intent.operation not in str(error.value)
        assert _snapshot(v) == before
        fenced(v)


def test_preempt_writer(monitored: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = monitored
    parked, resume = threading.Event(), threading.Event()
    sync = os.fsync

    def pause(fd: int) -> None:
        sync(fd)
        if os.readlink(f'/proc/self/fd/{fd}').endswith('/.sidecar.json.pending'):
            parked.set()
            assert resume.wait(10)

    monkeypatch.setattr(os, 'fsync', pause)
    with isolated(v, monkeypatch), ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(v.new().stage, v.intent, v.verify)
        try:
            assert parked.wait(5)
            with pytest.raises(Conflict, match='partial_cleanup: withdrawal pending'):
                v.new().withdraw()
            assert (v.control.path / 'veto').read_text() == 'failed-setup\n'
            assert not v.control.start('happyranch-connector.service')
            with pytest.raises(BlockingIOError):
                v.store().claim(v.other, lambda: v.other)
        finally:
            resume.set()
        with pytest.raises(Conflict):
            future.result(timeout=5)
        assert sorted(os.listdir(v.dest)) == ['.sidecar.json.pending', 'connector.json']
        assert journal(v)['phase'] == 'staging'
        with pytest.raises(Conflict, match='partial_cleanup'):
            v.new().withdraw()
        fenced(v)
    assert not v.control.holders


@pytest.mark.parametrize('cut', ['unlink', 'sync', 'readback', 'loss', 'late-job', 'lost-after', 'pending', 'torn',
                                 'proved', 'final'])
def test_removal_cuts(monitored: Any, monkeypatch: pytest.MonkeyPatch, cut: str) -> None:
    v = monitored
    with isolated(v, monkeypatch):
        v.new().stage(v.intent, v.verify)
        unlink, sync, stat = os.unlink, os.fsync, os.stat
        rename = type(v.io)._rename_provision_entry
        removed: list[str] = []
        hit: list[str] = []

        def fail() -> None:
            hit.append(cut)
            raise OSError('private synthetic diagnostic')

        def remove(name: str, *, dir_fd: int) -> None:
            if cut == 'unlink':
                fail()
            unlink(name, dir_fd=dir_fd)
            removed.append(name)

        def flush(fd: int) -> None:
            sync(fd)
            if removed and os.path.samestat(os.fstat(fd), v.dest.stat()):
                if cut == 'sync':
                    fail()
                if cut == 'lost-after':
                    hit.append(cut)
                    v.control.holders.clear()
                if cut == 'readback':
                    hit.append(cut)

        def inspect(name: Any, *args: Any, **kwargs: Any) -> os.stat_result:
            if cut == 'readback' and hit and name == FILES[-1]:
                fail()
            return stat(name, *args, **kwargs)

        def publish(fd: int, source: str, target: str, **kwargs: Any) -> None:
            if target == NAME and cut in ('pending', 'torn'):
                if cut == 'pending':
                    fail()
                rename(fd, source, target, **kwargs)
                fail()
            rename(fd, source, target, **kwargs)

        def query(*args: str) -> str:
            if 'list-jobs' in args:
                if cut in ('loss', 'late-job') and (v.state / ('.' + ANCHOR + '.pending')).exists():
                    hit.append(cut)
                    if cut == 'loss':
                        v.control.holders.clear()
                    else:
                        return '1 happyranch-connector.service start waiting'
                if cut in ('proved', 'final') and len(removed) == (1 if cut == 'proved' else 4):
                    if not any(v.state.glob('.*.pending')) and journal(v)['phase'] == 'withdrawing':
                        fail()
            return _native(*args)

        with monkeypatch.context() as patch:
            patch.setattr(os, 'unlink', remove)
            patch.setattr(os, 'fsync', flush)
            patch.setattr(os, 'stat', inspect)
            patch.setattr(type(v.io), '_rename_provision_entry', staticmethod(publish))
            patch.setattr(inventory, '_query', query)
            with pytest.raises(Conflict, match='^partial_cleanup: [a-z ._-]+$'):
                v.new().withdraw()
        assert hit and (cut != 'readback' or len(hit) == 2)
        count = 4 if cut == 'final' else int(cut in ('sync', 'readback', 'proved', 'lost-after'))
        assert removed == list(reversed(FILES))[:count]
        assert set(os.listdir(v.dest)) == set(FILES[:4-count])
        fenced(v)
        if cut in ('proved', 'final', 'unlink'):
            assert journal(v)['removed'] == count
            v.new().withdraw()
            assert journal(v)['phase'] == 'retired' and not os.listdir(v.dest)
        else:
            before = _snapshot(v)
            with pytest.raises(Conflict, match='partial_cleanup'):
                v.new().withdraw()
            assert _snapshot(v) == before


def test_exhaustion_and_bounds(monitored: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = monitored
    last = 2**63 - 1
    v.intent = v.live = v.control.claim = replace(v.intent, generation=last)
    put(v.state / NAME, v.intent.encode(), 0o600)
    put(v.state / ANCHOR, v.intent.anchor(), 0o600)
    with isolated(v, monkeypatch):
        v.new().stage(v.intent, v.verify)
        v.new().withdraw()
        data = (v.state / NAME).read_bytes()
        assert len(data) > 1024 and len(data) <= 4096 and len((v.state / ANCHOR).read_bytes()) == 64
        assert journal(v)['claim']['generation'] == last
        bound = source_record.Stage.parse(data)
        wide = (2**64 - 1,) * 2
        full = replace(bound, parent=wide, state=wide, etc=wide, destination=wide, user_home=wide, home=wide,
                       token=wide * 3, identities=(wide * 3,) * 4)
        assert len(full.encode()) <= 4096 and source_record.Stage.parse(full.encode()) == full
        for generation in (1, last, last + 1):
            attempt = replace(v.other, generation=generation)
            with pytest.raises(Conflict):
                v.store().claim(attempt, lambda: attempt)
        assert (v.state / NAME).read_bytes() == data
        with v.store()._exclusive() as held:
            for name, limit in ((NAME, 4096), (ANCHOR, 1024)):
                put(v.state / name, b'x' * limit, 0o600)
                assert len(source_record._read(held, v.io.root_owner, name)) == limit
                put(v.state / name, b'x' * (limit + 1), 0o600)
                with pytest.raises(Conflict):
                    source_record._read(held, v.io.root_owner, name)


@pytest.mark.parametrize('swap', ['member', 'source'])
def test_delayed_guard(monitored: Any, monkeypatch: pytest.MonkeyPatch, swap: str) -> None:
    """Replace a pinned name during the last guard read before unlink."""
    v = monitored
    with isolated(v, monkeypatch):
        v.new().stage(v.intent, v.verify)
        observed = v.control.observe
        candidate = v.dest / FILES[-1]
        target = candidate if swap == 'member' else v.source
        original = candidate.stat()
        replaced = []
        armed = False
        mount = source_provision.files._mount

        def track(fd: int) -> int:
            nonlocal armed
            result = mount(fd)
            if os.path.samestat(os.fstat(fd), original):
                armed = True
            return result

        def slow() -> Any:
            nonlocal armed
            facts = observed()
            if armed and not replaced:
                for fd in os.listdir('/proc/self/fd'):
                    try:
                        match = os.path.samestat(os.fstat(int(fd)), original)
                    except OSError:
                        continue
                    if match:
                        target.rename(v.root / 'saved')
                        put(target, b'foreign', 0o600)
                        replaced.append(target.stat().st_ino)
                        break
            armed = False
            return facts

        with monkeypatch.context() as patch:
            patch.setattr(source_provision.files, '_mount', track)
            patch.setattr(v.control, 'observe', slow)
            with pytest.raises(Conflict, match='partial_cleanup'):
                v.new().withdraw()
        assert replaced and target.exists()
        assert set(os.listdir(v.dest)) == set(FILES)
        assert target.stat().st_ino == replaced[0] and target.read_bytes() == b'foreign'
        fenced(v)


@pytest.mark.parametrize('fault', ['history', 'lost', 'queued'])
def test_terminal_witness(monitored: Any, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """The final protected CAS can block or fail after all four results are durable."""
    v = monitored
    with isolated(v, monkeypatch):
        v.new().stage(v.intent, v.verify)
        advance = v.control.advance
        hit = []

        def checkpoint(previous: str, current: str) -> None:
            terminal = json.loads((v.state / NAME).read_bytes())['phase'] == 'retired'
            if terminal:
                hit.append(fault)
                if fault == 'history':
                    raise OSError('history unavailable')
            advance(previous, current)
            if terminal and fault == 'lost':
                v.control.holders.clear()

        def query(*args: str) -> str:
            if hit and fault == 'queued' and 'list-jobs' in args:
                return '4 happyranch-connector.service start waiting'
            return _native(*args)

        with monkeypatch.context() as patch:
            patch.setattr(v.control, 'advance', checkpoint)
            patch.setattr(inventory, '_query', query)
            with pytest.raises(Conflict, match='^partial_cleanup: [a-z ._-]+$'):
                v.new().withdraw()
        assert hit == [fault] and not os.listdir(v.dest)
        with v.store()._exclusive() as held, pytest.raises(Conflict):
            source_record.release_epoch(held, v.io.root_owner)
        assert status(v) == 'source-uncertain'
        before = _snapshot(v)
        fenced(v)
        with pytest.raises(Conflict, match='partial_cleanup'):
            v.new().withdraw()
        assert _snapshot(v) == before


def test_terminal_reply_loss(monitored: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A committed witness with a lost reply needs a fresh directory sync before success."""
    v = monitored
    with isolated(v, monkeypatch):
        v.new().stage(v.intent, v.verify)
        rename, sync = type(v.io)._rename_provision_entry, os.fsync
        synced = []

        def interrupt(fd: int, source: str, target: str, **kwargs: Any) -> None:
            rename(fd, source, target, **kwargs)
            if target == ANCHOR and journal(v)['phase'] == 'retired':
                raise OSError('lost reply')

        def observe(fd: int) -> None:
            sync(fd)
            if os.path.samestat(os.fstat(fd), v.state.stat()):
                synced.append(True)

        with monkeypatch.context() as patch:
            patch.setattr(type(v.io), '_rename_provision_entry', staticmethod(interrupt))
            with pytest.raises(Conflict, match='partial_cleanup'):
                v.new().withdraw()
        assert journal(v)['phase'] == 'retired' and not os.listdir(v.dest)
        before = _snapshot(v)
        with monkeypatch.context() as patch:
            patch.setattr(os, 'fsync', observe)
            v.new().withdraw()
        assert synced and _snapshot(v) == before
        with v.store()._exclusive() as held:
            assert source_record.release_epoch(held, v.io.root_owner) == v.intent.generation
        previous = v.state.with_name('previous')
        v.state.rename(previous)
        v.state.mkdir(mode=0o700)
        for member in (NAME, ANCHOR):
            (previous / member).rename(v.state / member)
        with v.store()._exclusive() as held, pytest.raises(Conflict):
            source_record.release_epoch(held, v.io.root_owner)
        fenced(v)


@pytest.mark.parametrize('cut', ['sidecar', 'unlink', 'retirement'])
def test_late_source_read(monitored: Any, monkeypatch: pytest.MonkeyPatch, cut: str) -> None:
    """Lose authority inside the last source pread, before the effect syscall."""
    v = monitored
    with isolated(v, monkeypatch), ThreadPoolExecutor(max_workers=1) as pool:
        if cut != 'sidecar':
            v.new().stage(v.intent, v.verify)
        pending = v.dest / '.sidecar.json.pending' if cut == 'sidecar' else v.state / f'.{ANCHOR}.pending'
        sync, advance, read, unlink = os.fsync, v.control.advance, os.pread, os.unlink
        armed = False
        reads = []
        effects = []

        def flushed(fd: int) -> None:
            nonlocal armed
            sync(fd)
            if cut == 'sidecar' and os.readlink(f'/proc/self/fd/{fd}') == str(pending):
                armed = True

        def checkpoint(previous: str, current: str) -> None:
            nonlocal armed
            advance(previous, current)
            if cut == 'retirement' and json.loads((v.state / NAME).read_bytes())['phase'] == 'retired':
                assert pending.exists() and (v.control.path / 'watch').read_text().splitlines()[-1] == current
                armed = True

        def interrupt(fd: int, length: int, offset: int) -> bytes:
            data = read(fd, length, offset)
            if not os.path.samestat(os.fstat(fd), v.source.stat()):
                return data
            if cut == 'unlink':
                if sys._getframe(2).f_code.co_name != '_remove':
                    return data
                assert journal(v)['phase'] == 'removing' and journal(v)['removed'] == 0
            elif not armed:
                return data
            reads.append(cut)
            # Publication checks the source before and after native queries.
            if len(reads) == (1 if cut == 'unlink' else 2):
                if cut == 'sidecar':
                    assert pending.exists()
                    with pytest.raises(Conflict, match='^partial_cleanup: withdrawal pending$'):
                        pool.submit(v.new().withdraw).result(timeout=5)
                    assert (v.control.path / 'veto').read_text() == 'failed-setup\n'
                else:
                    v.control.observed['gaps'] = ('lost',)
            return data

        def remove(name: str, *, dir_fd: int) -> None:
            effects.append(name)
            unlink(name, dir_fd=dir_fd)

        with monkeypatch.context() as patch:
            patch.setattr(os, 'fsync', flushed)
            patch.setattr(v.control, 'advance', checkpoint)
            patch.setattr(os, 'pread', interrupt)
            patch.setattr(os, 'unlink', remove)
            if cut == 'sidecar':
                with pytest.raises(Conflict, match='fenced at sidecar.json'):
                    v.new().stage(v.intent, v.verify)
            else:
                with pytest.raises(Conflict, match='partial_cleanup: ' + (FILES[-1] if cut == 'unlink' else ANCHOR)):
                    v.new().withdraw()
        assert reads == [cut] * (1 if cut == 'unlink' else 2)
        if cut == 'sidecar':
            assert sorted(os.listdir(v.dest)) == [pending.name, FILES[0]]
            assert journal(v)['phase'] == 'staging' and not effects
        elif cut == 'unlink':
            assert not effects and set(os.listdir(v.dest)) == set(FILES)
            assert journal(v)['phase'] == 'removing' and journal(v)['removed'] == 0
        else:
            assert effects == list(reversed(FILES)) and not os.listdir(v.dest)
        epoch, admitted = None, False
        with v.store()._exclusive() as held:
            try:
                epoch = source_record.release_epoch(held, v.io.root_owner)
            except Conflict:
                pass
        try:
            with v.io._release_operation():
                admitted = True
        except InstallerError as error:
            assert str(error) == 'source ownership uncertain'
        assert (pending.exists(), epoch, admitted) == (cut != 'unlink', None, False)
        if cut == 'retirement':
            assert status(v) == 'source-uncertain' and (v.state / ANCHOR).read_bytes() != pending.read_bytes()
        with pytest.raises(Conflict):
            v.store().claim(v.other, lambda: v.other)
        before = _snapshot(v)
        with pytest.raises(Conflict, match='partial_cleanup'):
            v.new().withdraw()
        assert _snapshot(v) == before


@pytest.mark.parametrize('repeat', [False, True], ids=['resume', 'repeat'])
def test_aged_withdrawal(monitored: Any, monkeypatch: pytest.MonkeyPatch, repeat: bool) -> None:
    v = monitored
    with isolated(v, monkeypatch):
        stage = v.new().stage(v.intent, v.verify)
        advance, unlink = v.control.advance, os.unlink
        removed = []

        class Later(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return (datetime.fromisoformat(stage.issued_at) + timedelta(seconds=3601)).astimezone(tz)

        def checkpoint(previous: str, current: str) -> None:
            advance(previous, current)
            if journal(v)['phase'] == 'withdrawing' and journal(v)['removed'] == 1:
                raise OSError('lost reply after first result')

        def remove(name: str, *, dir_fd: int) -> None:
            unlink(name, dir_fd=dir_fd)
            removed.append(name)

        with monkeypatch.context() as patch:
            patch.setattr(installer, 'datetime', Later)
            with pytest.raises(Conflict):
                v.new().readback(v.intent, v.verify)
        if repeat:
            v.new().withdraw()
            assert journal(v)['phase'] == 'retired'
        else:
            with monkeypatch.context() as patch:
                patch.setattr(v.control, 'advance', checkpoint)
                with pytest.raises(Conflict, match='partial_cleanup'):
                    v.new().withdraw()
            assert journal(v)['phase'] == 'withdrawing' and journal(v)['removed'] == 1
            assert set(os.listdir(v.dest)) == set(FILES[:3])
        before = _snapshot(v), (v.control.path / 'watch').read_bytes()
        with monkeypatch.context() as patch:
            patch.setattr(installer, 'datetime', Later)
            patch.setattr(os, 'unlink', remove)
            v.new().withdraw()
        assert removed == ([] if repeat else list(reversed(FILES[:3])))
        assert journal(v)['phase'] == 'retired' and journal(v)['removed'] == 4
        assert not os.listdir(v.dest) and status(v) == 'free-matching'
        if repeat:
            assert before == (_snapshot(v), (v.control.path / 'watch').read_bytes())
        with v.store()._exclusive() as held:
            assert source_record.release_epoch(held, v.io.root_owner) == v.intent.generation
        with pytest.raises(Conflict):
            v.store().claim(v.intent, v.verify)
