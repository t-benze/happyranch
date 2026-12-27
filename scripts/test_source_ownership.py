"""C1/C3. Real temporary custody and independent Linux flock owners, no live services."""
import fcntl
import hashlib
import inspect
import io
import json
import multiprocessing
import os
import stat
import subprocess
import time
from dataclasses import replace
from pathlib import Path

import pytest

from runtime.remote_access import source_inventory as inventory
from runtime.remote_access.home_activation import HomeActivationError
from runtime.remote_access.home_activation_coordinator import ActivationRefused
from runtime.remote_access.installer import InstallerError
from runtime.remote_access.source_ownership import _SourceStore
from runtime.remote_access.source_record import Conflict, Intent, NAME, STATE
from scripts.test_home_activation_backend import composition


def test_torn_source_blocks_before_release(composition):
    v = composition
    snapshot = v.lifecycle.capture('Enable', os.getuid())
    pending = v.path('/var/lib/happyranch-remote-access/.source-home.json.pending')
    pending.touch(mode=0o600)
    with pytest.raises(InstallerError, match='source ownership'):
        v.lifecycle.dispatch('Enable', os.getuid(), 'enable', snapshot, deadline=time.monotonic() + 480)
    assert not v.calls and not v.account_creations and not v.mints
    assert not v.path('/etc/happyranch/daemon.token').exists()
    with pytest.raises(InstallerError, match='source ownership'):
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    assert not v.account_creations and not v.path('/etc/happyranch/daemon.token').exists()


def native(*args):
    if args[0] == '/usr/bin/dpkg-query':
        return 'happyranch installed 2-1\n'
    if args[0] == '/usr/bin/busctl':
        return 'b false'
    if args[0] == '/usr/bin/systemctl':
        if 'show' in args:
            return ('LoadState=loaded\nActiveState=inactive\nUnitFileState=static\n'
                    'NeedDaemonReload=no\nDropInPaths=\nFragmentPath=/usr/lib/systemd/system/' + args[-1])
        return ''
    if args == ('/usr/bin/getent', 'passwd'):
        return 'root:x:0:0::/root:/bin/sh'
    if args == ('/usr/bin/getent', 'group'):
        return 'root:x:0:'
    if args[0] == '/usr/bin/getent' and len(args) == 3:
        raise subprocess.CalledProcessError(2, args, output=b'')
    raise AssertionError('unexpected native operation')


def put(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def payload(root):
    members = {}
    for name in inventory.FIXED + inventory.NEW:
        path = root / name
        if name == inventory.PREFIX + '/bin/source-home-inspect':
            put(path, Path('packaging/linux/bin/source-home-inspect').read_bytes(), 0o755)
        elif name == inventory.UNIT_PATH + inventory.HELPER:
            put(path, Path('packaging/linux/systemd', inventory.HELPER).read_bytes())
        elif name.endswith('/build-info.json'):
            put(path, json.dumps(dict(source_sha='d' * 40)).encode())
        elif name.endswith('.py'):
            put(path, (Path('runtime/remote_access') / path.name).read_bytes())
        elif not path.exists():
            put(path, b'inert package fixture')
        if ('/bin/' in name or name.endswith(('/headscale', '/happyranch-home-ca', '/happyranch-home-admin'))):
            path.chmod(0o755)
        members[name] = [stat.S_IMODE(path.stat().st_mode), hashlib.sha256(path.read_bytes()).hexdigest()]
    python = root / inventory.PREFIX / 'python/bin/python3'
    if not python.is_symlink():
        python.symlink_to('python3.12')
    put(root / inventory.PREFIX / inventory.MANIFEST, json.dumps(dict(version='2-1', members=members)).encode())


def kernel(root):
    put(root / 'proc/1/status', b'Uid:\t0 0 0 0\n')
    (root / 'proc/1/exe').symlink_to('/usr/lib/systemd/systemd')
    put(root / 'proc/net/unix', b'Num RefCount Protocol Flags Type St Inode Path\n')
    for table in ('tcp', 'tcp6', 'udp', 'udp6'):
        put(root / 'proc/net' / table, b'sl local_address rem_address st\n')


def status(v):
    return inventory.inspect(v.root / inventory.PREFIX)


@pytest.fixture
def host(composition, monkeypatch):
    v = composition
    payload(v.root)
    kernel(v.root)
    for path in v.root.rglob('*'):
        if not path.is_symlink() and path.is_dir() and path.stat().st_mode & 0o022:
            path.chmod(0o755)
    monkeypatch.setattr(inventory, '_ROOT', v.root)
    monkeypatch.setattr(inventory, '_OWNER', v.io.root_owner)
    monkeypatch.setattr(inventory, '_query', native)
    v.intent = Intent(os.getuid(), '1' * 32, 123, 321, 815, '2' * 32, 1, '3' * 32,
                      '4' * 32, '5' * 32, '6' * 32)
    v.store = lambda: _SourceStore(root=v.root, root_owner=v.io.root_owner)
    assert status(v) == 'free-matching'
    return v


def metadata(root):
    return {str(path.relative_to(root)): (info.st_ino, info.st_uid, info.st_gid, info.st_mode,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            for path in root.rglob('*') if (info := path.lstat())}


def watch(monkeypatch):
    opened = []
    for module in (os, io):
        original = module.open

        def trace(path, *args, original=original, **kwargs):
            if isinstance(path, (str, bytes, Path)):
                opened.append(os.fsdecode(path).split('/')[-1])
            return original(path, *args, **kwargs)

        monkeypatch.setattr(module, 'open', trace)
    return opened


def losers(v, snapshot, monkeypatch):
    before = metadata(v.root)
    calls = list(v.calls)
    with monkeypatch.context() as patch:
        reads = watch(patch)
        for method in ('Enable', 'ReplaceFailed', 'Disable', 'RetryPolicyRenewal', 'IssueInvite', 'RefreshHomeAddress'):
            with pytest.raises(InstallerError, match='source ownership'):
                v.lifecycle.capture(method, os.getuid())
        for method, step in [('Enable', 'enable'), ('Disable', 'stop'), ('Disable', 'cleanup'),
                             ('ReplaceFailed', 'replace'), ('RetryPolicyRenewal', 'renew')]:
            with pytest.raises(InstallerError, match='source ownership'):
                v.lifecycle.dispatch(method, os.getuid(), step, snapshot, deadline=time.monotonic() + 480)
        for action in (lambda: v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home),
                       lambda: v.io.install(enrollment_key_file=v.fixture.token), v.io.uninstall,
                       v.io.prepare_headscale, v.io.cleanup_headscale, v.io.replace_failed,
                       v.io.stop_and_confirm):
            with pytest.raises(InstallerError, match='source ownership'):
                action()
        for action in (v.io.publish_home_units, v.io.publish_invite_config, v.io.renew_policy):
            with pytest.raises(HomeActivationError, match='state'):
                action()
        assert not {'daemon.token', 'enrollment.key', 'release-daemon.json', 'home-activation.json'} & set(reads)
    assert v.calls == calls and not v.account_creations and not v.mints and metadata(v.root) == before


def test_claim_restart_and_delayed_release(host, monkeypatch):
    v = host
    snap = v.lifecycle.capture('Enable', os.getuid())
    wrong = replace(v.intent, uid=v.intent.uid + 1)
    with pytest.raises(Conflict):
        v.store().claim(v.intent, lambda: wrong)
    assert status(v) == 'free-matching'
    v.store().claim(v.intent, lambda: v.intent)
    assert status(v) == 'source-intent'
    losers(v, snap, monkeypatch)
    for stale in (wrong, replace(v.intent, generation=2), replace(v.intent, operation='7' * 32)):
        with pytest.raises(Conflict):
            v.store().abandon(stale, lambda: stale)
    v.store().abandon(v.intent, lambda: v.intent)
    assert status(v) == 'free-matching'
    with pytest.raises(Conflict):
        v.store().claim(v.intent, lambda: v.intent)
    with pytest.raises(ActivationRefused):
        v.lifecycle.dispatch('Enable', os.getuid(), 'enable', snap, deadline=time.monotonic() + 480)
    assert not v.calls and not v.account_creations
    fresh = v.lifecycle.capture('Enable', os.getuid())
    assert fresh != snap
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', fresh,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    assert v.receipts.current().phase == 'ready'


@pytest.mark.parametrize('fault,expected', [
    ('off', 'retained-provision'), ('activation', 'activation-residue'), ('stale', 'resident-helper'),
    ('foreign', 'foreign-account'), ('pending', 'source-uncertain'), ('malformed', 'source-uncertain'),
    ('mixed', 'mixed-package'), ('link', 'unit-residue'), ('job', 'active-or-queued'),
    ('listener', 'occupied-port'), ('firewall', 'firewall-residue'), ('partial', 'partial-state'),
    ('unknown', 'unverified'), ('anchor', 'source-uncertain'), ('nss', 'foreign-account')])
def test_admission_inventory(host, monkeypatch, fault, expected):
    v = host
    if fault == 'off':
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    elif fault == 'activation':
        put(v.root / STATE / 'home-activation.json', b'{}', 0o600)
    elif fault == 'pending':
        put(v.root / STATE / '.source-home.json.pending', b'', 0o600)
    elif fault == 'malformed':
        put(v.root / STATE / NAME, b'{}', 0o600)
    elif fault == 'anchor':
        v.store().claim(v.intent, lambda: v.intent)
        put(v.root / STATE / NAME, replace(v.intent, phase='abandoned').encode(), 0o600)
    elif fault == 'mixed':
        put(v.root / inventory.SIBLINGS / 'source_record.py', b'old')
    elif fault == 'partial':
        (v.root / 'etc/happyranch').mkdir(mode=0o755)
        put(v.root / 'etc/happyranch/daemon.token', b'fixture', 0o600)
    elif fault == 'link':
        link = v.root / 'etc/systemd/system/test.target.wants/alias.service'
        link.parent.mkdir(parents=True)
        for parent in list(link.parents)[:3]:
            parent.chmod(0o755)
        link.symlink_to('/etc/systemd/system/happyranch-connector.service')
    elif fault == 'listener':
        put(v.root / 'proc/net/tcp6', b'sl local_address rem_address st\n1 00:6F1B 0 0A 0 0 0 0 0 0\n')
    elif fault == 'firewall':
        put(v.root / 'etc/ufw/user.rules', b'happyranch-home-headscale'.hex().encode())
        (v.root / 'etc/ufw').chmod(0o755)
    else:
        def observe(*args):
            if fault == 'unknown':
                raise TimeoutError()
            if fault == 'stale' and args[0].endswith('busctl'):
                return 'b true'
            if fault == 'job' and 'list-jobs' in args:
                return '12 happyranch-managed.target start waiting'
            if fault == 'foreign' and 'group' in args:
                return 'happyranch:x:800:'
            if fault == 'nss' and args == ('/usr/bin/getent', 'passwd', 'happyranch'):
                return 'happyranch:x:890:890::/nonexistent:/usr/sbin/nologin'
            return native(*args)
        monkeypatch.setattr(inventory, '_query', observe)
    before = metadata(v.root)
    calls = list(v.calls)
    with monkeypatch.context() as patch:
        reads = watch(patch)
        assert status(v) == expected
        with pytest.raises(Conflict):
            v.store().claim(v.intent, lambda: v.intent)
        assert 'daemon.token' not in reads
    assert metadata(v.root) == before and v.calls == calls


def test_busy_firewall_preserves_manual_rules(host):
    v = host
    lock = v.root / 'run/ufw.lock'
    put(lock, b'')
    for path in ('user.rules', 'user6.rules'):
        put(v.root / 'etc/ufw' / path, rules(path == 'user6.rules'))
    (v.root / 'etc/ufw').chmod(0o755)
    before = metadata(v.root)
    assert status(v) == 'free-matching'
    context = multiprocessing.get_context('fork')
    reader, writer = context.Pipe(duplex=False)

    def inspect_while_busy():
        writer.send(status(v))
        with pytest.raises(Conflict):
            v.store().claim(v.intent, lambda: v.intent)

    with lock.open('r+b') as owner:
        fcntl.lockf(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        process = context.Process(target=inspect_while_busy)
        process.start()
        process.join(8)
        if process.is_alive():
            process.kill()
            process.join(5)
        assert reader.poll(1) and reader.recv() == 'busy'
        assert process.exitcode == 0
    assert status(v) == 'free-matching'
    assert before == metadata(v.root)
    assert all((v.root / 'etc/ufw' / name).read_bytes() == rules(name == 'user6.rules') for name in ('user.rules', 'user6.rules'))


@pytest.mark.parametrize('winner', ['source', 'release'])
def test_parallel_owners(host, monkeypatch, winner):
    """Park the first writer inside its real lock. A second process must lose."""
    v = host
    snapshot = v.lifecycle.capture('Enable', os.getuid())
    context = multiprocessing.get_context('fork')
    entered, resume = context.Event(), context.Event()

    def park():
        entered.set()
        assert resume.wait(10)
        return v.intent

    def provision():
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)

    def first():
        if winner == 'source':
            v.store().claim(v.intent, park)
        else:
            original = v.io._input

            def pause(*args, **kwargs):
                park()
                return original(*args, **kwargs)

            v.io._input = pause
            provision()

    process = context.Process(target=first)
    process.start()
    try:
        assert entered.wait(8)
        before = metadata(v.root)
        with monkeypatch.context() as patch:
            reads = watch(patch)
            if winner == 'source':
                with pytest.raises(InstallerError, match='ownership unavailable'):
                    provision()
                with pytest.raises(HomeActivationError):
                    v.lifecycle.dispatch('Enable', os.getuid(), 'enable', snapshot, deadline=time.monotonic() + 480)
            else:
                with pytest.raises(BlockingIOError):
                    v.store().claim(v.intent, lambda: v.intent)
            assert 'daemon.token' not in reads
        assert metadata(v.root) == before and not v.calls and not v.account_creations
    finally:
        resume.set()
        process.join(10)
        if process.is_alive():
            process.kill()
            process.join(5)
    assert process.exitcode == 0
    if winner == 'source':
        assert status(v) == 'source-intent'
        losers(v, snapshot, monkeypatch)
    else:
        assert status(v) == 'retained-provision'
        with pytest.raises(Conflict):
            v.store().claim(v.intent, lambda: v.intent)
        assert not (v.root / STATE / NAME).exists()


@pytest.mark.parametrize('cut', ['pending', 'intent', 'durable'])
def test_writer_loss(host, monkeypatch, cut):
    v = host
    snapshot = v.lifecycle.capture('Enable', os.getuid())

    def writer():
        store = v.store()
        rename = store._io._rename_provision_entry

        def interrupt(parent, source, target, **kwargs):
            if target == NAME and cut == 'pending':
                os._exit(73)
            rename(parent, source, target, **kwargs)
            if target == NAME and cut == 'intent':
                os._exit(73)

        store._io._rename_provision_entry = interrupt
        store.claim(v.intent, lambda: v.intent)
        os._exit(73)

    process = multiprocessing.get_context('fork').Process(target=writer)
    process.start()
    process.join(10)
    if process.is_alive():
        process.kill()
        process.join(5)
    assert process.exitcode == 73
    losers(v, snapshot, monkeypatch)
    if cut == 'durable':
        assert status(v) == 'source-intent'
        put(v.root / STATE / 'home-activation.json', b'{}', 0o600)
    else:
        assert status(v) == 'source-uncertain'
    before = metadata(v.root)
    with pytest.raises(Conflict):
        v.store().abandon(v.intent, lambda: v.intent)
    assert metadata(v.root) == before


# Execute the unedited package entry under isolated system Python. Simulate
# root ownership only above scratch and in the staging tree. No host query.
DRIVER = r"""
import builtins, os, runpy, stat, subprocess, sys
from pathlib import Path
stage, root = map(Path, sys.argv[1:3])
entry = stage / 'opt/happyranch-desktop/bin/source-home-inspect'
units = sys.argv[3]
sys.argv = [str(entry), *sys.argv[4:]]
os.geteuid = lambda: 0
original = Path.lstat
def custody(path):
    info = original(path)
    if path in stage.parents or path.is_relative_to(stage):
        fields = list(info)
        fields[4:6] = [0, 0]
        if path in stage.parents:
            fields[0] = stat.S_IFDIR | 0o755
        return os.stat_result(fields)
    return info
Path.lstat = custody
load = builtins.__import__
def imports(name, *args, **kwargs):
    module = load(name, *args, **kwargs)
    if name == 'source_inventory':
        assert Path(module.__file__).is_relative_to(stage)
        assert Path(module.record.__file__).is_relative_to(stage)
        def parents(path):
            if path in stage.parents:
                fields = list(original(path))
                fields[4:6] = [os.getuid(), os.getgid()]
                fields[0] = stat.S_IFDIR | 0o755
                return os.stat_result(fields)
            return original(path)
        Path.lstat = parents
        module._ROOT = root
        module._OWNER = (os.getuid(), os.getgid())
        module._query = query
    return module
builtins.__import__ = imports
def query(*args):
    if 'list-units' in args:
        return units
    # Matching/older packages may retain a locked, unused service account.
    if (root / 'opt').exists():
        if args == ('/usr/bin/passwd', '-S', 'happyranch'):
            return 'happyranch L 01/01/2026 0 99999 7 -1'
        if args[0] == '/usr/bin/getent':
            row = {'group': 'happyranch:x:810:',
                   'passwd': 'happyranch:x:810:810::/nonexistent:/usr/sbin/nologin'}[args[1]]
            if len(args) == 2:
                return native(*args) + '\n' + row
            if args[2] in ('happyranch', '810'):
                return row
    if args[0].endswith('dpkg-query'):
        if not (root / 'opt').exists():
            return 'base installed 1\n'
        if (root / 'var/lib/dpkg').exists():
            return 'happyranch installed 1-1\n'
    if args[0].endswith('/dpkg') and args[1:] == ('--compare-versions','1-1','lt','2-1'):
        return ''
    return native(*args)
def trace(event, args):
    if event in ('subprocess.Popen', 'socket.connect', 'os.rename', 'os.mkdir', 'os.remove', 'os.chmod'):
        os._exit(88)
    if event == 'open' and (str(args[0]).endswith('daemon.token') or
                          args[2] & (os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_RDWR)):
        os._exit(89)
sys.addaudithook(trace)
runpy.run_path(str(entry), run_name='__main__')
"""


def test_shipped_entry(tmp_path):
    stage, root = tmp_path / 'stage', tmp_path / 'host'
    stage.mkdir(mode=0o700)
    root.mkdir(mode=0o700)
    payload(stage)
    kernel(root)
    put(tmp_path / 'source_inventory.py', b'raise AssertionError("foreign import")')

    def check(state, *args, units=''):
        for path in tmp_path.rglob('*'):
            if not path.is_symlink() and path.is_dir() and path.stat().st_mode & 0o022:
                path.chmod(0o755)
        before = metadata(tmp_path)
        result = subprocess.run(['/usr/bin/python3', '-ISB', '-c', inspect.getsource(native) + DRIVER,
                                 stage, root, units, *args], env={'PYTHONPATH': str(tmp_path)},
                                cwd=tmp_path, timeout=8, capture_output=True)
        assert result.stdout == (state + '\n').encode() and result.stderr == b''
        assert result.returncode == (0 if state.startswith('free-') else 1)
        assert metadata(tmp_path) == before

    check('invalid-invocation', '--target')
    check('free-absent')
    check('resident-helper', units='happyranch-remote-access-helper.service loaded inactive dead')
    payload(root)
    (root / STATE).mkdir(mode=0o700, parents=True)
    check('free-matching')
    put(root / 'etc/happyranch/daemon.token', b'fixture', 0o600)
    check('partial-state')
    (root / 'etc/happyranch/daemon.token').unlink()
    older(root)
    check('replace-only')


@pytest.mark.parametrize('operation', ['Enable', 'ReplaceFailed', 'Disable', 'timer', 'install', 'uninstall'])
def test_release_first_excludes_process(host, monkeypatch, operation):
    """Try the private claim while the real release operation is inside a native step."""
    v = host
    uid = os.getuid()
    if operation in ('ReplaceFailed', 'timer'):
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    if operation == 'ReplaceFailed':
        v.io.publish_home_units()
        v.states['happyranch-connector.service'] = 'failed'
    if operation in ('Disable', 'install'):
        assert v.lifecycle.dispatch('Enable', uid, 'enable', v.lifecycle.capture('Enable', uid),
                                    deadline=time.monotonic() + 480)['outcome'] == 'ready'
        v.observers.close()

    context = multiprocessing.get_context('fork')
    start, done = context.Event(), context.Event()

    def compete():
        assert start.wait(10)
        try:
            with pytest.raises(BlockingIOError):
                v.store().claim(v.intent, lambda: v.intent)
        finally:
            done.set()

    process = context.Process(target=compete)
    process.start()
    calls = []

    def pause(owner, name):
        action = getattr(owner, name)

        def observe(*args, **kwargs):
            calls.append(name)
            start.set()
            assert done.wait(8), 'claim did not observe exclusion'
            return action(*args, **kwargs)

        monkeypatch.setattr(owner, name, observe)

    try:
        if operation == 'timer':
            pause(v.io, '_renew_policy_locked')
            v.io.renew_policy()
        elif operation in ('install', 'uninstall'):
            if operation == 'install':
                # Model an active socket consumer during the five-unit drift check.
                v.states['happyranch-release-verifier.service'] = 'active'
                pause(v.io.manager, 'enable')
                assert len(v.io.install()) == 5
            else:
                pause(v.io.manager, 'stop')
                v.io.uninstall()
        else:
            step, owner, name = {
                'Enable': ('enable', v.io, '_input'),
                'Disable': ('stop', v.lifecycle, '_stop_policy'),
                'ReplaceFailed': ('replace', v.io, 'begin_replacement'),
            }[operation]
            snapshot = v.lifecycle.capture(operation, uid)
            pause(owner, name)
            try:
                result = v.lifecycle.dispatch(operation, uid, step, snapshot, deadline=time.monotonic() + 480)
            except HomeActivationError:
                assert operation == 'ReplaceFailed' and v.io.replacement_inventory().journal_generation
            else:
                assert result['outcome'] == {'Enable': 'ready', 'Disable': 'in_progress',
                                            'ReplaceFailed': 'off'}[operation]
    finally:
        process.join(2)
        if process.is_alive():
            process.kill()
            process.join(5)
    assert process.exitcode == 0 and calls and not (v.root / STATE / NAME).exists()


@pytest.mark.parametrize('parked', ['claim', 'anchor', 'provision', 'nested'])
def test_displaced_writer(host, parked):
    from runtime.remote_access import source_record

    v = host
    context = multiprocessing.get_context('fork')
    ready, resume = context.Event(), context.Event()
    directory = v.root / STATE
    effects = []

    def pause():
        effects.append((list(v.calls), list(v.account_creations), list(v.mints)))
        ready.set()
        assert resume.wait(10)
        return v.intent

    def provision():
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)

    def first():
        store = v.store()
        with pytest.raises((InstallerError, HomeActivationError, Conflict)):
            if parked == 'claim':
                store.claim(v.intent, pause)
            elif parked == 'anchor':
                publish = store._publish_record

                def pause_second(path, *args, **kwargs):
                    if path.endswith(source_record.ANCHOR):
                        pause()
                    publish(path, *args, **kwargs)

                store._publish_record = pause_second
                store.claim(v.intent, lambda: v.intent)
            elif parked == 'nested':
                with v.io._release_operation():
                    pause()
                    provision()
            else:
                write = v.io._write_provision_file

                def publish_first(*args, **kwargs):
                    if not ready.is_set():
                        pause()
                    write(*args, **kwargs)

                v.io._write_provision_file = publish_first
                provision()
        assert effects == [(v.calls, v.account_creations, v.mints)]

    child = context.Process(target=first)
    child.start()
    release = parked in ('claim', 'anchor')
    try:
        assert ready.wait(8)
        directory.rename(directory.with_name('retained-fixture'))
        directory.mkdir(mode=0o700)
        if release:
            provision()
        else:
            v.store().claim(v.intent, lambda: v.intent)
        before = metadata(v.root)
    finally:
        resume.set()
        child.join(10)
        if child.is_alive():
            child.kill()
            child.join(3)
    assert child.exitcode == 0
    files = {'connector.json', 'sidecar.json', 'policy.json', 'daemon.token',
             'release-daemon.json', 'provision.json'}
    assert {p.name for p in (v.root / 'etc/happyranch').glob('*')} == (files if release else set())
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        assert source_record.current(fd, v.io.root_owner) == (None if release else v.intent)
    finally:
        os.close(fd)
    assert metadata(v.root) == before
    assert status(v) == ('retained-provision' if release else 'source-intent')


@pytest.mark.parametrize('alias', ['etc/ufw/user.rules', 'run/ufw.lock', 'etc/systemd/system/other.service'])
def test_aliased_credential_never_opened(host, monkeypatch, alias):
    v = host
    token = v.root / 'etc/happyranch/daemon.token'
    if 'systemd' in alias:
        # A synthetic release-home credential outside config inventory.
        token = v.fixture.home / 'daemon.token'
    put(token, b'', 0o600)
    (v.root / 'etc/ufw').mkdir(mode=0o755)
    if 'systemd' in alias:
        for name in ('user.rules', 'user6.rules'):
            put(v.root / 'etc/ufw' / name, rules(name == 'user6.rules'))
    target = v.root / alias
    target.parent.mkdir(parents=True, exist_ok=True)
    os.link(token, target)
    for parent in target.parents:
        if parent == v.root:
            break
        parent.chmod(0o755)
    opened = []
    original = os.open
    inode = token.stat()

    def trace(*args, **kwargs):
        fd = original(*args, **kwargs)
        if os.path.samestat(os.fstat(fd), inode):
            opened.append(fd)
        return fd

    monkeypatch.setattr(os, 'open', trace)
    assert status(v) == 'unverified'
    with pytest.raises(Conflict):
        v.store().claim(v.intent, lambda: v.intent)
    assert opened == []


@pytest.mark.parametrize('retire', [False, True])
@pytest.mark.parametrize('drift', ['wants', 'drop-in', 'activation', 'audit', 'backup', 'config',
                                    'comments', 'incomplete', 'wrong-family'])
def test_inventory_drift(host, drift, retire):
    v = host
    if retire:
        v.store().claim(v.intent, lambda: v.intent)
    if drift in ('wants', 'drop-in', 'activation'):
        leaf = {'wants': 'etc/systemd/system/maintenance.target',
                'drop-in': 'usr/lib/systemd/system/other.service.d/home.conf',
                'activation': 'usr/share/dbus-1/system-services/other.service'}[drift]
        put(v.root / leaf, (b'[D-BUS Service]\nSystemdService=' if drift == 'activation'
                            else b'[Unit]\nWants=') + b'happyranch-headscale.service\n')
    elif drift in ('audit', 'backup'):
        put(v.root / STATE / ('home-audit.jsonl' + ('.1' if drift == 'backup' else '')),
            b' ' * (1048576 + 1), 0o600)
    elif drift == 'config':
        (v.root / 'etc/happyranch').mkdir(mode=0o700)
    else:
        put(v.root / 'etc/ufw/user.rules', rules(False))
        put(v.root / 'etc/ufw/user6.rules', {'comments': b'# *filter\n# COMMIT\n',
            'incomplete': b'*filter\nCOMMIT\n', 'wrong-family': rules(False)}[drift])
    for path in v.root.rglob('*'):
        if not path.is_symlink() and path.is_dir() and path.stat().st_mode & 0o022:
            path.chmod(0o755)
    before = metadata(v.root)
    if not retire:
        assert status(v) not in ('free-absent', 'free-matching', 'replace-only')
    with pytest.raises(Conflict):
        (v.store().abandon if retire else v.store().claim)(v.intent, lambda: v.intent)
    assert metadata(v.root) == before
    if retire:
        assert status(v) == 'source-intent'


def rules(ipv6):
    chain = b'ufw6-user-' if ipv6 else b'ufw-user-'
    definitions = b''.join(b':' + chain + name + b' - [0:0]\n' for name in (b'input', b'output', b'forward'))
    return b'*filter\n' + definitions + b'-A ' + chain + b'input -p tcp --dport 28443 -j ACCEPT\nCOMMIT\n'


def test_query_capture(monkeypatch):
    limit = 4 << 20
    children = []
    popen = subprocess.Popen

    def produce(*args, **kwargs):
        child = popen(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, 'Popen', produce)
    python = '/usr/bin/python3'
    assert len(inventory._query(python, '-I', '-c', f"print('x'*{limit},end='')")) == limit
    # The overflow byte precedes a delay. A post-capture check will time out.
    with pytest.raises(inventory._Stop):
        inventory._query(python, '-I', '-c', f"import time; print('x'*{limit},flush=True); time.sleep(5)")
    with pytest.raises(subprocess.CalledProcessError) as error:
        inventory._query(python, '-I', '-c', 'raise SystemExit(2)')
    assert error.value.returncode == 2 and error.value.stdout == b''
    with pytest.raises(subprocess.TimeoutExpired):
        inventory._query(python, '-I', '-c', 'import time; time.sleep(5)')
    assert len(children) == 4 and all(child.returncode is not None for child in children)


def older(root):
    generation = inventory.SIBLINGS + 'helper_generation.py'
    put(root / generation, Path('runtime/remote_access/helper_generation.py').read_bytes())
    names = sorted({*inventory.FIXED, *inventory.NEW, inventory.PREFIX + '/' + inventory.MANIFEST, generation})
    sums = ''.join(hashlib.md5((root / name).read_bytes()).hexdigest() + '  ' + name + '\n'
                   for name in names)
    put(root / 'var/lib/dpkg/info/happyranch.md5sums', sums.encode())


@pytest.mark.parametrize('fault', ['mode', 'old-mode', 'missing', 'extra', 'drift', 'desktop', 'bundled', 'unknown'])
def test_package_eligibility(host, monkeypatch, fault):
    v = host
    stage = v.root / 'trusted'
    stage.mkdir(mode=0o700)
    for name in (*inventory.FIXED, *inventory.NEW, inventory.PREFIX + '/' + inventory.MANIFEST):
        path = v.root / name
        put(stage / name, path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
    (stage / inventory.PREFIX / 'python/bin/python3').symlink_to('python3.12')
    for directory in stage.rglob('*'):
        if not directory.is_symlink() and directory.is_dir():
            directory.chmod(0o755)
    if fault == 'mode':
        assert inventory.inspect(stage / inventory.PREFIX) == 'free-matching'
        for root in (stage, v.root):
            path = root / inventory.PREFIX / inventory.MANIFEST
            spec = json.loads(path.read_bytes())
            key = inventory.PREFIX + '/python/bin/python3.12'
            spec['members'][key][0] = 0o644
            (root / key).chmod(0o644)
            put(path, json.dumps(spec).encode())
    else:
        def query(*args):
            if args[0].endswith('dpkg-query'):
                return 'happyranch installed 1-1\n'
            if args == ('/usr/bin/dpkg', '--compare-versions', '1-1', 'lt', '2-1'):
                return ''
            return native(*args)

        monkeypatch.setattr(inventory, '_query', query)
        older(v.root)
        for path in (v.root / 'var/lib/dpkg', v.root / 'var/lib/dpkg/info'):
            path.chmod(0o755)
        assert inventory.inspect(stage / inventory.PREFIX) == 'replace-only'
        sibling = v.root / inventory.SIBLINGS / 'helper_generation.py'
        if fault == 'missing':
            sibling.unlink()
        elif fault == 'extra':
            put(sibling.with_name('unexpected.py'), b'')
        elif fault == 'drift':
            put(sibling, b'outdated')
        elif fault == 'old-mode':
            (v.root / inventory.PREFIX / 'python/bin/python3.12').chmod(0o644)
        else:
            proc = v.root / 'proc/711'
            put(proc / 'status', b'Uid:\t1001 1001 1001 1001\n')
            (proc / 'exe').symlink_to('/opt/happyranch-desktop/python/bin/python3.12'
                                      if fault == 'bundled' else '/usr/bin/python3.12')
            if fault != 'unknown':
                put(proc / 'cmdline', b'/usr/bin/python3\0-I\0/opt/happyranch-desktop/share/happyranch/'
                                      b'desktop/happyranch_window.py\0--prefix\0/opt/happyranch-desktop\0')
    before = metadata(v.root)
    result = inventory.inspect(stage / inventory.PREFIX)
    if fault in ('desktop', 'bundled'):
        assert result == 'active-package'
    else:
        assert result in ('mixed-package', 'unverified')
    assert metadata(v.root) == before


@pytest.mark.parametrize('change', ['legacy', 'epoch'])
def test_changed_release_admission(host, change):
    from runtime.remote_access.source_record import ANCHOR

    v = host
    directory = v.root / STATE
    if change == 'legacy':
        directory.rename(directory.with_name('prior'))
    with pytest.raises(InstallerError):
        with v.io._release_operation():
            if change == 'legacy':
                directory.mkdir(mode=0o700)
                fd = os.open(directory.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    with pytest.raises(BlockingIOError):
                        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                finally:
                    os.close(fd)
            else:
                retired = replace(v.intent, phase='abandoned')
                put(directory / NAME, retired.encode(), 0o600)
                put(directory / ANCHOR, retired.anchor(), 0o600)
            before = metadata(v.root)
            v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    assert metadata(v.root) == before
    assert not v.calls and not v.account_creations and not v.mints
