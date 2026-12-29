"""V1/V2/V4, P1, C1–3 at the private, non-serving Linux stage."""
from __future__ import annotations

import builtins
import hashlib
import io
import json
import os
import pwd
import stat
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from runtime.remote_access import source_inventory as inventory
from runtime.remote_access.home_activation import HomeActivationError
from runtime.remote_access.installer import InstallerError
from runtime.remote_access.source_record import ANCHOR, NAME, STATE, Conflict
from scripts.test_source_ownership import composition, host, metadata, native, put, status

FILES = ('connector.json', 'sidecar.json', 'policy.json', 'daemon.token')
REFUSAL = (Conflict, InstallerError, HomeActivationError, OSError)


def _native(*args: str) -> str:
    if args == ('/usr/bin/passwd', '-S', 'happyranch'):
        return 'happyranch L 01/01/2026 0 99999 7 -1'
    if args[0] == '/usr/bin/getent':
        row = {'group': 'happyranch:x:810:',
               'passwd': 'happyranch:x:810:810::/nonexistent:/usr/sbin/nologin'}[args[1]]
        if len(args) == 2:
            return native(*args) + '\n' + row
        if args[2] in ('happyranch', '810'):
            return row
    return native(*args)


@pytest.fixture
def claimed(host: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    v = host
    v.state = v.root / STATE
    v.dest = v.root / 'etc/happyranch'
    v.source = v.root / 'home/operator/.happyranch/daemon.token'
    put(v.source, os.urandom(32).hex().encode(), 0o600)
    v.source.parent.chmod(0o700)
    v.source.parent.parent.chmod(0o700)
    (v.root / "home").chmod(0o755)
    v.live = v.intent
    v.verify = lambda: replace(v.live) if v.live is not None else None
    monkeypatch.setattr(inventory, '_query', _native)
    monkeypatch.setattr(pwd, 'getpwall', lambda: [
        SimpleNamespace(pw_uid=v.intent.uid, pw_dir='/home/operator', pw_name=v.fixture.user)])

    # Model the process root and the two service ownership fields only.
    # Keep the kernel's descriptor identity, links, mode, content and timestamps.
    real_open, real_stat, real_fstat = os.open, os.stat, os.fstat
    owners = {}

    def enter(path: Any, *args: Any, **kwargs: Any) -> int:
        return real_open(v.root if path == '/proc/self/root' else path, *args, **kwargs)

    def chown(fd: int, uid: int, gid: int) -> None:
        info = real_fstat(fd)
        owners[info.st_dev, info.st_ino] = uid, gid

    def observe(info: os.stat_result) -> os.stat_result:
        owner = owners.get((info.st_dev, info.st_ino))
        if owner is None:
            return info
        values, extra = info.__reduce__()[1]
        return os.stat_result((*values[:4], *owner, *values[6:]), extra)

    monkeypatch.setattr(os, 'open', enter)
    monkeypatch.setattr(os, 'fchown', chown)
    monkeypatch.setattr(os, 'fstat', lambda fd: observe(real_fstat(fd)))
    monkeypatch.setattr(os, 'stat', lambda *a, **kw: observe(real_stat(*a, **kw)))
    v.other = replace(v.intent, generation=2, operation='7' * 32, launch='8' * 32,
                      pid=124, start=322, listener=816, home_id='9' * 32,
                      control_plane_id='a' * 32, connector_id='b' * 32)
    with isolated(v, monkeypatch):
        v.store().claim(v.intent, v.verify)
    return v


@contextmanager
def isolated(v: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Count transient opens, including descriptor reopens, and compare release custody."""
    release = v.fixture.home
    before = metadata(release), v.fixture.token.read_bytes()
    protected = v.fixture.token.stat()
    effects = list(v.calls), list(v.mints), list(v.account_creations), list(v.fixture.manager.calls)
    opened = []
    with monkeypatch.context() as patch:
        for module in (builtins, io, os):
            original = module.open

            def trace(*args: Any, original: Any = original, module: Any = module, **kwargs: Any) -> Any:
                result = original(*args, **kwargs)
                fd = result if isinstance(result, int) else result.fileno()
                target = Path(os.readlink(f'/proc/self/fd/{fd}'))
                path_only = module is os and len(args) > 1 and args[1] & os.O_PATH
                if (target.is_relative_to(release) or target.name in ('release-daemon.json', 'enrollment.key')
                        or (not path_only and os.path.samestat(protected, os.fstat(fd)))):
                    opened.append(fd)
                return result

            patch.setattr(module, 'open', trace)
        yield
    assert len(opened) == 0
    unchanged = (metadata(release), v.fixture.token.read_bytes()) == before
    assert unchanged
    assert (v.calls, v.mints, v.account_creations, v.fixture.manager.calls) == effects


def fenced(v: Any) -> None:
    before = metadata(v.root)
    with pytest.raises(Conflict):
        v.store().abandon(v.intent, v.verify)
    with pytest.raises(Conflict):
        v.store().claim(replace(v.intent, generation=2), v.verify)
    with pytest.raises(Conflict):
        v.store().claim(v.other, lambda: replace(v.other))
    with pytest.raises(REFUSAL):
        v.store().stage(v.intent, v.verify)
    with pytest.raises(InstallerError, match='source ownership'):
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    assert metadata(v.root) == before


def test_checked_stage(claimed: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = claimed
    with isolated(v, monkeypatch):
        staged = v.store().stage(v.intent, v.verify)
        assert v.store().readback(v.intent, v.verify) == staged
        assert status(v) == 'source-intent'
        data = (v.state / NAME).read_bytes()
        assert (v.state / ANCHOR).read_bytes() == hashlib.sha256(data).hexdigest().encode()
        record = json.loads(data)
        assert record['format'] == 'source-stage@1' and record['phase'] == 'staged'
        assert record['claim'] == json.loads(v.intent.encode())
        for key, directory in (('user_home', v.source.parent.parent), ('home', v.source.parent),
                               ('state', v.state), ('etc', v.dest.parent), ('destination', v.dest)):
            info = directory.stat()
            assert record[key] == [info.st_dev, info.st_ino]
        token = v.source.stat()
        assert record['token'] == [token.st_dev, token.st_ino, token.st_mode, token.st_size,
                                   token.st_ctime_ns, token.st_mtime_ns]
        assert record['service'] == [810, 810]
        assert set(record['members']) == {p.name for p in v.dest.iterdir()} == set(FILES)
        assert set(os.listdir(v.state)) == {NAME, ANCHOR}
        for path in [*v.dest.iterdir(), *v.state.iterdir()]:
            info = path.stat()
            assert info.st_nlink == 1 and stat.S_ISREG(info.st_mode)
            owner = (810, 810) if path.name == 'daemon.token' else (v.io.root_owner[0], 810)
            if path.parent == v.state:
                owner = v.io.root_owner
            assert (info.st_uid, info.st_gid) == owner
            assert stat.S_IMODE(info.st_mode) == (0o640 if path.name in FILES[:3] else 0o600)
            if path.parent == v.dest:
                member = record['members'][path.name]
                assert member['identity'][:2] == [info.st_dev, info.st_ino]
                assert member['digest'] == hashlib.sha256(path.read_bytes()).hexdigest()
        cfg, side, policy = [json.loads((v.dest / key).read_bytes()) for key in FILES[:3]]
        assert (cfg['home_id'], cfg['connector_id'], cfg['managed']['control_plane_id']) == (
            v.intent.home_id, v.intent.connector_id, v.intent.control_plane_id)
        assert cfg['tenant_id'] == record['tenant_id']
        assert cfg['managed']['profile'] == side['Profile'] == 'linux-managed-identity-v1'
        assert 'daemon_port' not in cfg and cfg['excluded_daemon_ports'] == [8765]
        assert cfg['daemon_token_path'] == '/etc/happyranch/daemon.token'
        assert side == dict(Profile='linux-managed-identity-v1', StateDir='/var/lib/happyranch-tsnet-sidecar',
                            RoleIdentity='home-sidecar-' + v.intent.home_id, DERPPolicy='private-only',
                            ListenAddr=':443', ExcludedDaemonPorts=[8765])
        assert policy['artifact'] == json.loads(Path('runtime/remote_access/route_policy.json').read_bytes())
        assert (policy['revision'], policy['state'], policy['max_age_seconds']) == (1, 'active', 3600)
        equal = (v.dest / FILES[-1]).read_bytes() == v.source.read_bytes()
        assert equal and not (v.dest / FILES[-1]).samefile(v.source)
        fenced(v)


@pytest.mark.parametrize('fault', ['generation', 'operation', 'launch', 'identity', 'owner', 'mode',
                                   'hardlink', 'symlink', 'account', 'mixed', 'queued', 'foreign'])
def test_refuse_before_stage(claimed: Any, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    v = claimed
    if fault == 'generation':
        v.live = replace(v.intent, generation=2)
    elif fault in ('operation', 'launch'):
        v.live = replace(v.intent, **{fault: '9' * 32})
    elif fault == 'identity':
        v.live = replace(v.intent, connector_id='8' * 32)
    elif fault == 'owner':
        with v.source.open() as handle:
            os.fchown(handle.fileno(), 810, 810)
    elif fault == 'mode':
        v.source.chmod(0o640)
    elif fault in ('hardlink', 'symlink'):
        v.source.unlink()
        getattr(v.source, fault + '_to')(v.fixture.token)
    elif fault == 'account':
        monkeypatch.setattr(inventory, '_query', native)
    elif fault == 'mixed':
        put(v.root / inventory.SIBLINGS / 'source_record.py', b'other')
    elif fault == 'queued':
        monkeypatch.setattr(inventory, '_query', lambda *a: '1 happyranch-connector.service start'
                            if 'list-jobs' in a else _native(*a))
    else:
        put(v.dest / 'release-daemon.json', b'foreign')
        v.dest.chmod(0o755)
    before = metadata(v.root)
    with isolated(v, monkeypatch), pytest.raises(Conflict, match='live claim and custody'):
        v.store().stage(v.intent, v.verify)
    assert metadata(v.root) == before and (v.state / NAME).read_bytes() == v.intent.encode()


def _exchange(path: Path) -> None:
    old = path.with_suffix('.previous')
    path.rename(old)
    put(path, old.read_bytes(), stat.S_IMODE(old.stat().st_mode))


def _replace_user_home(source: Path) -> None:
    home = source.parent.parent
    old = home.with_name('previous')
    home.rename(old)
    home.mkdir(mode=0o700)
    (old / '.happyranch').rename(source.parent)


def _queue_helper(patch: pytest.MonkeyPatch, seen: list[str]) -> None:
    def query(*args: str) -> str:
        if 'list-jobs' in args:
            seen.append('queued')
            return f'1 {inventory.HELPER} start waiting'
        return _native(*args)

    patch.setattr(inventory, '_query', query)


def _late_passwd(patch: pytest.MonkeyPatch, source: Path, lose: Callable[[], None]) -> None:
    """Change native evidence during the unchanged NSS reply after the input reread."""
    read, lookup = os.pread, pwd.getpwall

    def delayed() -> Any:
        rows = lookup()
        patch.setattr(pwd, 'getpwall', lookup)
        lose()
        return rows

    def compare(fd: int, size: int, offset: int) -> bytes:
        assert os.path.samestat(os.fstat(fd), source.stat())
        data = read(fd, size, offset)
        patch.setattr(os, 'pread', read)
        patch.setattr(pwd, 'getpwall', delayed)
        return data

    patch.setattr(os, 'pread', compare)


def _during_show(patch: pytest.MonkeyPatch, fault: str, seen: list[str]) -> None:
    """A helper start arrives while the unrelated renewal service is answering."""
    started = False

    def query(*args: str) -> str:
        nonlocal started
        reply = _native(*args)
        if not started and 'show' in args and args[-1] == inventory.RENEW + '.service':
            started = True
            seen.append(fault)
        if started and fault == 'show-queued' and 'list-jobs' in args:
            return f'1 {inventory.HELPER} start waiting'
        if started and fault == 'show-running' and 'list-units' in args:
            return f'{inventory.HELPER} loaded active running'
        return reply

    patch.setattr(inventory, '_query', query)


def _snapshot(v: Any) -> tuple:
    return metadata(v.root), {path: hashlib.sha256(path.read_bytes()).digest()
                              for directory in (v.state, v.dest) for path in directory.iterdir()}


@pytest.mark.parametrize('fault', ['revoked', 'late-passwd', 'queued', 'token', 'bytes', 'home', 'user-home',
                                   'state', 'destination', 'member', 'pending', 'collision', 'service',
                                   'show-queued', 'show-running'])
def test_delayed_publication(claimed: Any, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    v = claimed
    pending = v.dest / '.sidecar.json.pending'
    reached = []
    seen = []
    snapshots = []
    sync = os.fsync

    def revoke() -> None:
        assert pending.exists()
        seen.append('late-passwd')
        v.live = None

    def delay(fd: int) -> None:
        sync(fd)
        if Path(os.readlink(f'/proc/self/fd/{fd}')) != pending:
            return
        reached.append(True)
        if fault == 'revoked':
            v.live = None
        elif fault == 'late-passwd':
            _late_passwd(patch, v.source, revoke)
        elif fault == 'queued':
            _queue_helper(patch, seen)
        elif fault.startswith('show-'):
            snapshots.append(_snapshot(v))
            _during_show(patch, fault, seen)
        elif fault == 'token':
            _exchange(v.source)
        elif fault == 'bytes':
            v.source.write_bytes(os.urandom(32).hex().encode())
        elif fault == 'home':
            v.source.parent.rename(v.source.parent.with_name('detached'))
            put(v.source, b'synthetic', 0o600)
            v.source.parent.chmod(0o700)
        elif fault == 'user-home':
            _replace_user_home(v.source)
        elif fault in ('state', 'destination'):
            directory = v.state if fault == 'state' else v.dest
            old = directory.with_name('detached')
            directory.rename(old)
            directory.mkdir(mode=0o700 if fault == 'state' else 0o755)
            if fault == 'state':
                for name in (NAME, ANCHOR):
                    put(directory / name, (old / name).read_bytes(), 0o600)
        elif fault == 'member':
            _exchange(v.dest / FILES[0])
        elif fault == 'pending':
            _exchange(pending)
        elif fault == 'collision':
            put(v.dest / FILES[1], b'foreign')
        else:
            monkeypatch.setattr(inventory, '_query', native)

    with isolated(v, monkeypatch):
        with monkeypatch.context() as patch, pytest.raises(REFUSAL):
            patch.setattr(os, 'fsync', delay)
            v.store().stage(v.intent, v.verify)
        assert reached == [True]
        if fault in ('late-passwd', 'queued', 'show-queued', 'show-running'):
            assert seen == [fault]
            assert set(os.listdir(v.dest)) == {FILES[0], pending.name}
            assert set(os.listdir(v.state)) == {NAME, ANCHOR}
            data = (v.state / NAME).read_bytes()
            assert json.loads(data)['claim'] == json.loads(v.intent.encode())
            assert (v.state / ANCHOR).read_bytes() == hashlib.sha256(data).hexdigest().encode()
        directory = v.dest.with_name('detached') if fault == 'destination' else v.dest
        assert (directory / pending.name).exists()
        if fault == 'collision':
            assert (v.dest / FILES[1]).read_bytes() == b'foreign'
        else:
            assert not (directory / FILES[1]).exists()
        assert not any((v.dest / key).exists() for key in FILES[2:])
        v.live = v.intent
        assert json.loads((v.state / NAME).read_bytes())['phase'] == 'staging'
        with pytest.raises(Conflict, match='incomplete or foreign binding'):
            v.store().readback(v.intent, v.verify)
        fenced(v)
        if fault.startswith('show-'):
            assert snapshots == [_snapshot(v)]


@pytest.mark.parametrize('cut', range(8))
@pytest.mark.parametrize('when', ['synced', 'renamed'])
def test_interruption(claimed: Any, monkeypatch: pytest.MonkeyPatch, cut: int, when: str) -> None:
    v = claimed
    order = [NAME, ANCHOR, *FILES, NAME, ANCHOR]
    seen, synced = [], []
    sync = os.fsync
    store = v.store()
    rename = store._io._rename_provision_entry

    def interrupt(fd: int) -> None:
        sync(fd)
        path = Path(os.readlink(f'/proc/self/fd/{fd}'))
        if path.name.endswith('.pending'):
            synced.append(path.name[1:-8])
            if when == 'synced' and len(synced) == cut + 1:
                raise InterruptedError

    def publish(parent: int, source: str, name: str, **kw: Any) -> None:
        if name in FILES:
            data = (v.state / NAME).read_bytes()
            obj = json.loads(data)
            assert obj['phase'] == 'staging' and obj['claim'] == json.loads(v.intent.encode())
            assert set(obj['members']) == set(FILES)
            assert (v.state / ANCHOR).read_bytes() == hashlib.sha256(data).hexdigest().encode()
        rename(parent, source, name, **kw)
        seen.append(name)
        if when == 'renamed' and len(seen) == cut + 1:
            raise InterruptedError

    with isolated(v, monkeypatch):
        with monkeypatch.context() as patch:
            patch.setattr(os, 'fsync', interrupt)
            patch.setattr(store._io, '_rename_provision_entry', publish)
            with pytest.raises(Conflict, match='fenced at ' + order[cut]):
                store.stage(v.intent, v.verify)
        assert synced == order[:cut + 1] and seen == order[:cut + (when == 'renamed')]
        assert {name for name in FILES if (v.dest / name).exists()} == set(seen).intersection(FILES)
        if when == 'synced':
            directory = v.dest if order[cut] in FILES else v.state
            assert (directory / f'.{order[cut]}.pending').exists()
        before = metadata(v.root)
        if when == 'renamed' and cut == 7:
            assert v.store().readback(v.intent, v.verify).claim == v.intent
        else:
            with pytest.raises(Conflict, match='fenced at'):
                v.store().readback(v.intent, v.verify)
        assert metadata(v.root) == before
        fenced(v)


@pytest.mark.parametrize('fault', ['launch', 'witness', 'input', 'user-home', 'directory',
                                   'extra', 'timeout', 'manifest', *FILES])
def test_restart_drift(claimed: Any, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    v = claimed
    with isolated(v, monkeypatch):
        v.store().stage(v.intent, v.verify)
        if fault == 'launch':
            v.live = replace(v.intent, launch='a' * 32)
        elif fault == 'witness':
            (v.state / ANCHOR).unlink()
        elif fault == 'input':
            _exchange(v.source)
        elif fault == 'user-home':
            _replace_user_home(v.source)
        elif fault == 'manifest':
            put(v.root / inventory.PREFIX / inventory.MANIFEST, b'{}')
        elif fault == 'timeout':
            def unavailable(*args: str) -> str:
                if 'list-jobs' in args:
                    raise subprocess.TimeoutExpired(args, 4)
                return _native(*args)
            monkeypatch.setattr(inventory, '_query', unavailable)
        elif fault == 'directory':
            old = v.dest.with_name('old')
            v.dest.rename(old)
            v.dest.mkdir(mode=0o755)
            for name in FILES:
                (old / name).rename(v.dest / name)
        elif fault == 'extra':
            put(v.dest / 'provision.json', b'foreign')
        else:
            member = v.dest / fault
            copy = member.with_name('replacement')
            put(copy, member.read_bytes(), stat.S_IMODE(member.stat().st_mode))
            with copy.open() as f:
                os.fchown(f.fileno(), member.stat().st_uid, member.stat().st_gid)
            copy.replace(member)
        before = metadata(v.root)
        reason = 'fenced at source inventory' if fault in ('manifest', 'timeout') else 'fenced at'
        with pytest.raises(Conflict, match=reason):
            v.store().readback(v.intent, v.verify)
        assert metadata(v.root) == before
        fenced(v)


@pytest.mark.parametrize('winner', ['source', 'abandon', 'release', 'other'])
def test_delayed_writer(claimed: Any, monkeypatch: pytest.MonkeyPatch, winner: str) -> None:
    v = claimed
    parked, resume = threading.Event(), threading.Event()
    stale = v.store()

    def verify() -> Any:
        parked.set()
        assert resume.wait(8)
        return v.intent

    def provision() -> None:
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)

    def first() -> None:
        if winner == 'source':
            v.store().stage(v.intent, verify)
        elif winner == 'abandon':
            v.store().abandon(v.intent, verify)
        elif winner == 'release':
            with v.io._release_operation():
                verify()
                provision()
        else:
            def confirm_other() -> Any:
                verify()
                return other
            v.store().claim(other, confirm_other)

    other = v.other
    if winner in ('release', 'other'):
        with isolated(v, monkeypatch):
            v.store().abandon(v.intent, v.verify)
    # Trace the entire source operation. Only the successful packaged writer
    # may touch the synthetic release after the contenders have returned.
    trace = isolated(v, monkeypatch) if winner != 'release' else nullcontext()
    with trace, ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(first)
        try:
            assert parked.wait(5)
            before = metadata(v.root)
            with isolated(v, monkeypatch) if winner == 'release' else nullcontext():
                with pytest.raises(BlockingIOError):
                    v.store().claim(other, lambda: replace(other))
                with pytest.raises(BlockingIOError):
                    stale.stage(v.intent, v.verify)
                with pytest.raises(BlockingIOError):
                    stale.abandon(v.intent, v.verify)
                # A still-live intent vetoes even the pre-flock packaged read.
                reason = ('source ownership uncertain' if winner in ('source', 'abandon')
                          else 'activation ownership unavailable')
                with pytest.raises(InstallerError, match=reason):
                    provision()
                assert metadata(v.root) == before
        finally:
            resume.set()
        future.result(timeout=10)

    with isolated(v, monkeypatch):
        before = metadata(v.root)
        with pytest.raises(Conflict):
            stale.stage(v.intent, v.verify)
        with pytest.raises(Conflict):
            stale.abandon(v.intent, v.verify)
        assert metadata(v.root) == before
        if winner == 'source':
            assert v.store().readback(v.intent, v.verify).claim == v.intent
            fenced(v)
        elif winner == 'other':
            assert (v.state / NAME).read_bytes() == other.encode()
            assert v.store().stage(other, lambda: replace(other)).claim == other
            assert v.store().readback(other, lambda: replace(other)).claim == other
            with pytest.raises(InstallerError, match='source ownership'):
                provision()
        else:
            assert (v.state / NAME).read_bytes() == replace(v.intent, phase='abandoned').encode()
        if winner in ('source', 'other'):
            expected = v.intent if winner == 'source' else other
            data = (v.state / NAME).read_bytes()
            assert json.loads(data)['claim'] == json.loads(expected.encode())
            assert (v.state / ANCHOR).read_bytes() == hashlib.sha256(data).hexdigest().encode()
            cfg = json.loads((v.dest / FILES[0]).read_bytes())
            assert (cfg['home_id'], cfg['connector_id'], cfg['managed']['control_plane_id']) == (
                expected.home_id, expected.connector_id, expected.control_plane_id)
    if winner == 'abandon':
        assert status(v) == 'free-matching'
        provision()
    if winner in ('release', 'abandon'):
        assert status(v) == 'retained-provision'
        assert json.loads((v.dest / FILES[0]).read_bytes())['excluded_daemon_ports'] == [8765]
        assert json.loads((v.dest / FILES[1]).read_bytes())['ExcludedDaemonPorts'] == [8765]
        with isolated(v, monkeypatch), pytest.raises(Conflict):
            v.store().claim(other, lambda: other)


@pytest.mark.parametrize('loss', ['consent', 'policy', 'stage-passwd', 'stage-queued',
                                  'fresh-passwd', 'fresh-queued', 'stage-show-queued', 'fresh-show-queued',
                                  'stage-show-running', 'fresh-show-running'])
def test_final_readback_loss(claimed: Any, monkeypatch: pytest.MonkeyPatch, loss: str) -> None:
    v = claimed
    if loss.startswith(('stage-', 'fresh-')):
        _late_readback(v, monkeypatch, loss)
        return
    observed = []
    sync = os.fsync

    def lose(fd: int) -> None:
        sync(fd)
        if os.path.samestat(os.fstat(fd), v.state.stat()):
            observed.append(True)
            if len(observed) == 4:
                if loss == 'consent':
                    v.live = None
                else:
                    (v.dest / 'policy.json').write_bytes(b'changed')

    monkeypatch.setattr(os, 'fsync', lose)
    with isolated(v, monkeypatch):
        with pytest.raises(Conflict, match='fenced at'):
            v.store().stage(v.intent, v.verify)
        assert len(observed) == 4
        with pytest.raises(Conflict, match='fenced at'):
            v.store().readback(v.intent, v.verify)
        v.live = v.intent
        if loss == 'consent':
            assert v.store().readback(v.intent, v.verify).claim == v.intent
        else:
            with pytest.raises(Conflict, match='policy.json'):
                v.store().readback(v.intent, v.verify)
        fenced(v)


def _late_readback(v: Any, monkeypatch: pytest.MonkeyPatch, loss: str) -> None:
    seen = []
    snapshots = []
    fault = loss.split('-', 1)[1]

    def lose() -> None:
        seen.append('passwd')
        snapshots.append(_snapshot(v))
        if loss.endswith('queued'):
            _queue_helper(patch, seen)
        else:
            v.live = None

    def observe(*args: Any, **kwargs: Any) -> Any:
        stream = original(*args, **kwargs)
        if (Path(os.readlink(f'/proc/self/fd/{stream.fileno()}')) == v.dest / FILES[-1]
                and json.loads((v.state / NAME).read_bytes())['phase'] == 'staged'):
            # The complete pair exists and the reader has opened the last member for data.
            seen.append('copy')
            if fault.startswith('show-'):
                snapshots.append(_snapshot(v))
                _during_show(patch, fault, seen)
            else:
                _late_passwd(patch, v.source, lose)
        return stream

    with isolated(v, monkeypatch):
        fresh = loss.startswith('fresh-')
        staged = v.store().stage(v.intent, v.verify) if fresh else None
        before = _snapshot(v) if fresh else None
        with monkeypatch.context() as patch:
            original = builtins.open
            patch.setattr(builtins, 'open', observe)
            action = v.store().readback if fresh else v.store().stage
            with pytest.raises(Conflict, match='final proof and witness'):
                action(v.intent, v.verify)
                pytest.fail(f'{loss} returned success after {seen}')
            if fault.startswith('show-'):
                assert seen == ['copy', fault]
                assert snapshots == [_snapshot(v)]
            else:
                assert seen == ['copy', 'passwd'] + (['queued'] if loss.endswith('queued') else [])
            with pytest.raises(Conflict):
                v.store().readback(v.intent, v.verify)
        assert set(os.listdir(v.dest)) == set(FILES)
        assert set(os.listdir(v.state)) == {NAME, ANCHOR}
        assert snapshots == [_snapshot(v)]
        if fresh:
            assert snapshots == [before]
        v.live = v.intent
        with pytest.raises(Conflict):
            v.store().readback(v.intent, lambda: v.other)
        recovered = v.store().readback(v.intent, v.verify)
        assert recovered.claim == v.intent and (not fresh or recovered == staged)
        assert recovered.encode() == (v.state / NAME).read_bytes()
        assert recovered.anchor() == (v.state / ANCHOR).read_bytes()
        assert snapshots == [_snapshot(v)]
        fenced(v)


def test_swap_during_inventory(claimed: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = claimed
    reached = []
    original = v.source.stat()

    def inventory_delay(*args: str) -> str:
        if not reached and 'list-jobs' in args:
            _exchange(v.source)
            reached.append(True)
        return _native(*args)

    monkeypatch.setattr(inventory, '_query', inventory_delay)
    with isolated(v, monkeypatch):
        with pytest.raises(Conflict, match='live claim and custody'):
            v.store().stage(v.intent, v.verify)
        assert reached and not os.path.samestat(original, v.source.stat())
        assert (v.state / NAME).read_bytes() == v.intent.encode()
        assert not v.dest.exists() or not any(v.dest.iterdir())
