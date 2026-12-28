"""L/F. Private bus activation and real processes from an extracted Linux package."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import errno
import fcntl
import hashlib
import inspect
import json
import os
from pathlib import Path
import runpy
import select
import signal
import socket
import subprocess
import unittest
import uuid
from typing import Any, Iterator

from scripts.test_source_home import venue, direct, snapshot

# Isolated system-Python bootstrap only. Map the native manager, passwd,
# desktop and root identities in the private fixture. No host bus or units.
DRIVER = r'''
import importlib.util, os, runpy, socket, struct, subprocess, sys, time, types
from pathlib import Path
from gi.repository import Gio, GLib
root = Path(__file__).parent
prefix = root / 'stage/opt/happyranch-desktop'
here = prefix / 'libexec/remote-access'
mode = sys.argv[1]
sys.argv = sys.argv[:1]
uid = os.getuid()
os.environ['HOME'] = str(root)
runpy.run_path(str(root / 'sitecustomize.py'))
address = (root / 'address').read_text()
def connect():
    return Gio.DBusConnection.new_for_address_sync(address,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
def load(path, bindings=None):
    spec = importlib.util.spec_from_file_location('fixture_' + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    vars(module).update(bindings or {})
    spec.loader.exec_module(module)
    return module
if mode == 'bounded':
    try:
        result = subprocess.run(['/usr/bin/python3', '-I', '-B', __file__, 'helper'], cwd=root, timeout=5)
    except subprocess.TimeoutExpired:
        (root / 'bootstrap-timeout').touch()  # subprocess.run killed and reaped the helper.
        raise SystemExit(1)
    raise SystemExit(result.returncode)
if mode == 'release':
    bus = connect()
    for method in ('StatusV2', 'Disable'):
        try:
            bus.call_sync('ai.happyranch.RemoteAccess1', '/ai/happyranch/RemoteAccess1',
                          'ai.happyranch.RemoteAccess1', method, None, None, Gio.DBusCallFlags.NONE, 4000, None)
        except GLib.Error as error:
            assert Gio.DBusError.get_remote_error(error).endswith('.owner_mismatch')
        else:
            raise AssertionError(method)
        if method == 'StatusV2':
            node, = bus.call_sync('ai.happyranch.RemoteAccess1', '/ai/happyranch/RemoteAccess1/Source',
                'org.freedesktop.DBus.Introspectable', 'Introspect', None, None,
                Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()
            assert ('ai.happyranch.RemoteAccess1.Source1' in node) == (root / 'intact').exists()
    raise SystemExit()
if mode == 'launch':
    launcher = runpy.run_path(str(prefix / 'bin/happyranch-source-home-v1'))
    call = launcher['_call']
    def mapped(bus, method, *args, **kwargs):
        value = call(bus, method, *args, **kwargs)
        return (0,) if method == 'GetConnectionUnixUser' and value == (uid,) else value
    launcher['main'].__globals__['_call'] = mapped
    open_bus = Gio.DBusConnection.new_for_address_sync
    def mapped_open(target, *args):
        assert target == 'unix:path=/run/dbus/system_bus_socket'
        return open_bus(address, *args)
    Gio.DBusConnection.new_for_address_sync = mapped_open
    raise SystemExit(launcher['main']())

(root / mode).write_text(str(os.getpid()))
def configure(w):
    inv = w.inventory
    inv._ROOT = root / 'stage'
    inv._OWNER = uid, os.getgid()
    inv.os = types.SimpleNamespace(**{**vars(os), 'geteuid': lambda: 0})
    w.ADDRESS = b'\0hr-test-' + (root / 'label').read_bytes()
    process = w.proof._process
    w.proof._process = lambda pid, expected: process(pid, uid if expected == 0 else expected)
    def pause(packet):
        (root / 'packet').write_text(packet[1:].hex())
        (root / 'packet').rename(root / 'paused')
        end = time.monotonic() + 3
        while not (root / 'resume').exists():
            assert time.monotonic() < end
            time.sleep(.005)

    class Socket(socket.socket):
        def sendall(self, value, *args):
            if mode == 'watcher' and len(value) == 17 and self.getpeername() == w.ADDRESS:
                with (root / 'packets').open('a') as stream:
                    print(value[:1].decode(), value[1:].hex(), file=stream)
            return super().sendall(value, *args)

        def recv(self, *args):
            value = super().recv(*args)
            if (root / 'cut').exists():
                if mode == 'helper' and self.getsockname() == w.ADDRESS and not value:
                    (root / 'peer-eof').touch()
                if mode == 'watcher' and not (root / 'paused').exists():
                    cut = (root / 'cut').read_text()
                    commit = len(value) == 17 and value[:1] == b'C' and self.getpeername() == w.ADDRESS
                    if (cut == 'challenge' and value == b'!') or (cut == 'commit' and commit):
                        pause(value)
                    elif cut == 'manifest' and commit:
                        # Arm only after C. Suspend the real open in _receive's final build().
                        def barrier(event, args):
                            if (event == 'open' and args[0] == str(w.PREFIX / inv.MANIFEST)
                                    and not (root / 'paused').exists()):
                                pause(value)
                        sys.addaudithook(barrier)
                    elif cut == 'expiry' and commit:
                        (root / 'committed').write_text(value[1:].hex())
                    elif cut == 'expiry' and value == b'!' and (root / 'committed').exists():
                        # Cross the original Arm deadline during the last real challenge.
                        w.time = types.SimpleNamespace(monotonic=lambda: time.monotonic() + 120)
                        (root / 'expired').touch()
            if (mode == 'helper' and self.getsockname() == w.ADDRESS
                    and len(value) == 17 and value.startswith(b'A') and (root / 'pause').exists()):
                (root / 'after-ack').touch()
                end = time.monotonic() + 4
                while not (root / 'resume').exists() and time.monotonic() < end:
                    time.sleep(.02)
            return value

        def getsockopt(self, level, kind, *args):
            value = super().getsockopt(level, kind, *args)
            if kind == socket.SO_PEERCRED and w.ADDRESS in (self.getsockname(), self.getpeername()):
                pid, user, gid = struct.unpack('3i', value)
                assert user == uid
                return struct.pack('3i', pid, 0, gid)
            return value
    socket.socket = Socket
    def unit(name, pid):
        assert name in (inv.HELPER, inv.WATCHER)
        assert pid == int((root / ('helper' if name == inv.HELPER else 'watcher')).read_text())
    inv.running_unit = unit
    def query(*args):
        if args[0] == '/usr/bin/busctl':
            return {'GetNameOwner': 's "' + helper.connection.get_unique_name() + '"',
                    'GetConnectionUnixProcessID': 'u ' + str(os.getpid()),
                    'GetConnectionUnixUser': 'u 0'}[args[-3]]
        if args[:4] == ('/usr/bin/systemctl', '--system', '--no-ask-password', 'start'):
            assert args[4:] == (inv.WATCHER,)
            (root / 'watch-exit').unlink(missing_ok=True)
            subprocess.Popen(['/usr/bin/python3','-I','-B',__file__,'unit'], cwd='/', env={'HOME':str(root)},
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True)
            return ''
        if args[0] == '/usr/bin/dpkg-query':
            return 'happyranch installed 0.1.0-1'
        if args[-1] == 'list-units' and (root / 'watch-exit').exists():
            state = 'inactive dead' if (root / 'watch-exit').read_text() == '0' else 'failed failed'
            (root / 'inventory-row').write_text(state)
            return inv.WATCHER + ' loaded ' + state
        if (root / 'mount').exists():
            if args[:2] == ('/usr/bin/passwd', '-S'):
                return 'happyranch L 01/01/2026 0 99999 7 -1'
            if args[0] == '/usr/bin/getent':
                row = {'group': 'happyranch:x:810:',
                       'passwd': 'happyranch:x:810:810::/nonexistent:/usr/sbin/nologin'}[args[1]]
                if len(args) == 2:
                    return native(*args) + '\n' + row
                if args[2] in ('happyranch', '810'):
                    return row
        return native(*args)
    if (root / 'mount').exists():
        def service_stat(path):
            info = lstat(path)
            if path == inv._ROOT / 'run/happyranch-connector':
                return os.stat_result((*info[:4], 810, 810, *info[6:]))
            return info
        Path.lstat = service_stat
    inv._query = query
    return w
if mode == 'unit':
    if (root / 'slow').exists() or (root / 'cut').exists():
        import select
        daemon_fd = os.pidfd_open(int((root / '.happyranch/daemon.pid').read_text()))
    result = subprocess.run(['/usr/bin/python3','-I','-B',__file__,'watcher'])
    if 'daemon_fd' in globals():
        if not select.select([daemon_fd], [], [], 0)[0]:
            (root / 'early-exit').touch()
        os.close(daemon_fd)
    (root / 'unit-result').write_text(str(result.returncode))
    (root / 'unit-result').rename(root / 'watch-exit')
    raise SystemExit(result.returncode)
if mode == 'watcher':
    w = configure(load(here / 'source_watcher.py'))
    w._boot_build = w.build()
    w.os = types.SimpleNamespace(**{**vars(os), 'geteuid': lambda: 0, 'getppid': lambda: 1})
    try:
        w.main()
    except SystemExit as error:
        (root / 'watch-failure').write_text(type(error.__context__).__name__)
        raise
    raise SystemExit()
# Execute the staged zero-option entry, including the first manifest access.
# Map only fixed installed paths and identities. Keep the real data opens.
import builtins
from unittest.mock import patch
fixed = Path('/opt/happyranch-desktop')
manifest = fixed / 'source-home-manifest.json'
def staged(path):
    return root / 'stage' / path.relative_to('/')
lstat = Path.lstat
def owned(info):
    return os.stat_result((*info[:4], 0, 0, *info[6:]),
                          dict(st_mtime_ns=info.st_mtime_ns, st_ctime_ns=info.st_ctime_ns))
def mapped_stat(path):
    if path in (fixed.parent, fixed, manifest):
        path = staged(path)
    info = lstat(path)
    if path.is_relative_to(root / 'stage/opt'):
        return owned(info)
    return info
def map_open(original):
    def opened(path, *args, **kwargs):
        if isinstance(path, (str, Path)) and Path(path) == manifest:
            (root / 'data-open').touch()
            path = staged(manifest)
        return original(path, *args, **kwargs)
    return opened
fstat = os.fstat
def mapped_fd(fd):
    info = fstat(fd)
    return owned(info) if Path(os.readlink(f'/proc/self/fd/{fd}')) == staged(manifest) else info
def bootstrap(path, *, run_name, init_globals):
    global module
    assert Path(path) == fixed / 'libexec/remote-access/remote_access_helper.py' and run_name == '__main__'
    module = load(staged(Path(path)), init_globals)
    assert module._source_record.release_epoch
entry = runpy.run_path
with patch.object(Path, 'lstat', mapped_stat), patch.object(runpy, 'run_path', bootstrap), \
     patch.object(builtins, 'open', map_open(open)), patch.object(os, 'open', map_open(os.open)), \
     patch.object(os, 'fstat', mapped_fd):
    entry(str(prefix / 'bin/happyranch-remote-access-helper'), run_name='__main__')
service = module._source_service
if service is not None:
    configure(service.watcher)
    service._desktop = lambda connection, user, pid: 'active-local' if user == uid else None
    def launcher(pid, module):
        assert (root / 'driver.py').as_posix().encode() in Path(f'/proc/{pid}/cmdline').read_bytes()
    service._launcher = launcher
    idle = GLib.idle_add
    def schedule(callback, *args):
        if args and args[0] == 'Verify' and (root / 'mount').exists():
            (root / 'verified').touch()
        if args and args[0] == 'Enable' and (root / 'delay').exists():
            (root / 'queued').touch()
            def deliver():
                if not (root / 'resume').exists():
                    return True
                return callback(*args)
            return GLib.timeout_add(20, deliver)
        return idle(callback, *args)
    GLib.idle_add = schedule
def refuse(uid):
    raise module.OwnerRefused('owner_mismatch')
module.bootstrap_owner = refuse
def mounts(path):
    assert path in module.SERVICE_PATHS
    with (root / 'mounts').open('a') as log:
        print(path, file=log)
    if path != '/run/happyranch-connector' or not (root / 'mount').exists():
        raise FileNotFoundError
    kind = (root / 'mount').read_text()
    if kind == 'unknown':
        raise PermissionError
    if kind == 'change':
        kind = 'ro' if (root / 'verified').exists() else 'rw'
    return types.SimpleNamespace(f_flag=os.ST_RDONLY if kind == 'ro' else 0)
module.os = types.SimpleNamespace(**{**vars(os), 'statvfs': mounts})
connection = connect()
if (root / 'slow').exists() or (root / 'cut').exists():
    # Observe only the terminal disposition for the original source Enable.
    pending = set()
    def observe(bus, message, incoming, data):
        if incoming and message.get_path() == service.OBJECT and message.get_member() == 'Enable':
            pending.add((message.get_sender(), message.get_serial()))
        if not incoming and (message.get_destination(), message.get_reply_serial()) in pending:
            if helper.inflight is None:
                (root / 'slot-free').touch()
            with (root / 'replies').open('a') as stream:
                print(message.get_error_name() or 'success', file=stream)
        return message
    connection.add_filter(observe, None)
# RequestName can dispatch StatusV2 immediately on Gio's message thread.
# Install the private audit path before construction publishes the name.
audit = module._home_audit.HomeAudit(root / 'stage/var/lib/happyranch-remote-access/home-audit.jsonl',
                                    uid=uid, gid=os.getgid())
with patch.object(module._home_audit, 'HomeAudit', return_value=audit):
    helper = module.RemoteAccessHelper(connection)
read_uid = helper._uid
helper._uid = lambda owner: 0 if owner == helper.authority.get_name_owner() else read_uid(owner)
def interrupt():
    if (root / 'disconnect').exists():
        helper.inflight.arm._channel.shutdown(socket.SHUT_RDWR)
        (root / 'disconnected').touch()
        return False
    return True
GLib.timeout_add(20, interrupt)
module.IDLE_SECONDS = 4 if (root / 'mount').exists() else 1
loop = GLib.MainLoop()
GLib.timeout_add(100, helper._idle, loop)
try:
    loop.run()
finally:
    helper.close()
    connection.close_sync(None)
    (root / 'helper-exit').touch()
'''

# The isolated next owner exercises the private verifier only after both
# original processes exit. It has no listener, service, grant or durable claim.
CONSUMER = r'''
import http.client, os, time
from pathlib import Path
root = Path(os.environ['HOME'])
def preflight(uid):
    return uid == os.getuid()
def hold(owner, operation):
    (root / 'holding').touch()
    while not (root / 'read').exists():
        time.sleep(.02)
    for attempt in range(2):
        port = owner.resolve()
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
        try:
            conn.connect()
            conn.auto_open = False
            owner.confirm(conn.sock.getsockname()[1], port)
            token = (root / '.happyranch/daemon.token').read_text().strip()
            conn.request('GET', '/api/v1/orgs/alpha/tasks/TASK-901', headers={'Authorization':'Bearer ' + token})
            response = conn.getresponse()
            assert response.status == 200 and b'S-private-record' in response.read()
        finally:
            conn.close()
    (root / 'read-ok').touch()
    if (root / 'slow').exists():
        while not (root / 'draining').exists():
            time.sleep(.02)
        for _ in range(2):
            try:
                owner.resolve()
            except OSError:
                continue
            raise AssertionError('proof survived listener loss')
        (root / 'refused').touch()
    time.sleep(25)
'''


@contextmanager
def cold(*, complete: bool = True, release: str = "", mount: str = "", delay: bool = False,
         slow: bool = False, cut: str = "") -> Iterator:
    with venue() as (root, env, _, _, _), ExitStack() as stack:
        from scripts.test_remote_access_helper import Authority, connect, eventually
        from scripts.test_source_ownership import native, kernel
        from runtime.remote_access import source_launcher as client
        packaging = runpy.run_path('packaging/linux/test_build_deb.py')
        builder = packaging['DebPackageTests']()
        builder.work = root
        assert builder.build(builder.payload()).returncode == 0
        stage = root / 'stage'
        subprocess.run(['dpkg-deb', '-x', next((root / 'dist').glob('*.deb')), stage], check=True)
        kernel(stage)
        prefix = stage / 'opt/happyranch-desktop'
        if complete:
            path = prefix / 'libexec/remote-access/source_activation.py'
            path.write_text(CONSUMER)
            path.chmod(0o644)
            manifest = prefix / 'source-home-manifest.json'
            data = json.loads(manifest.read_bytes())
            data['members'][str(path.relative_to(stage))] = [0o644, hashlib.sha256(path.read_bytes()).hexdigest()]
            manifest.write_text(json.dumps(data))
        if delay:
            (root / 'delay').touch()
        if cut:
            (root / 'cut').write_text(cut)
        if slow:
            (root / 'slow').touch()
            with (root / 'sitecustomize.py').open('a') as script:
                script.write('''
if "runtime.daemon" in sys.orig_argv and (root / "slow").exists():
    import asyncio, uvicorn
    drain = uvicorn.Server._wait_tasks_to_complete
    async def delayed(server):
        (root / "draining").touch()
        await asyncio.sleep(4.1)
        await drain(server)
        (root / "drained").touch()
    uvicorn.Server._wait_tasks_to_complete = delayed
''')
        if mount:
            (root / 'mounts').touch()
            (root / 'mount').write_text(mount)
            (stage / 'run/happyranch-connector').mkdir(mode=0o755, parents=True)
        if release:
            service = prefix / 'libexec/remote-access/source_service.py'
            manifest = prefix / 'source-home-manifest.json'
            if release == 'intact':
                (root / 'intact').touch()
            elif release == 'missing':
                service.unlink()
            elif release == 'no-manifest':
                manifest.unlink()
            elif release == 'fifo':
                manifest.unlink()
                os.mkfifo(manifest, 0o600)
            elif release == 'unsafe':
                manifest.chmod(0o666)
            elif release == 'link':
                manifest.rename(prefix / 'other')
                manifest.symlink_to('other')
            elif release == 'oversize':
                with manifest.open('ab') as stream:
                    stream.truncate((4 << 20) + 1)
            elif release == 'invalid':
                manifest.write_bytes(b'{')
            elif release == 'partial':
                service.with_name('source_watcher.py').unlink()
            else:
                service.write_text(service.read_text() + "\nPath(" + repr(str(root / 'executed')) + ").touch()\n")
        driver = root / 'driver.py'
        driver.write_text(inspect.getsource(native) + DRIVER)
        label = uuid.uuid4().hex
        (root / 'label').write_text(label)
        services = root / 'services'
        services.mkdir()
        mode = 'bounded' if release else 'helper'
        (services / (client.BUS + '.service')).write_text(
            f'[D-BUS Service]\nName={client.BUS}\nExec=/usr/bin/python3 -I -B {driver} {mode}\n')
        config = root / 'cold.conf'
        config.write_text('<busconfig><type>session</type><apparmor mode="disabled"/>'
            f'<listen>unix:abstract=hr-cold-{label}</listen><servicedir>{services}</servicedir>'
            '<auth>EXTERNAL</auth><policy context="default"><allow own="*"/>'
            '<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>')
        daemon = subprocess.Popen(['/usr/bin/dbus-daemon', '--config-file=' + str(config),
                                   '--print-address', '--nofork'], cwd=root, stdout=subprocess.PIPE, text=True)
        stack.callback(daemon.communicate, timeout=3)
        stack.callback(daemon.terminate)
        address = daemon.stdout.readline().strip()
        assert address.startswith('unix:abstract=hr-cold-')
        (root / 'address').write_text(address)
        connection = connect(address)
        stack.callback(connection.close_sync, None)

        class DelayedAuthority(Authority):
            hold_cancel = False

            def method(self, connection: Any, sender: str, path: str, interface: str, method: str,
                       parameters: Any, invocation: Any) -> None:
                if self.hold_cancel and method == 'CancelCheckAuthorization':
                    self.ack = invocation
                    self.cancels.append(parameters.unpack()[0])
                    return
                super().method(connection, sender, path, interface, method, parameters, invocation)

        auth = DelayedAuthority(connection)
        assert client._call(connection, 'NameHasOwner') == (False,)
        release_home = root / '.local/share/happyranch'
        before = snapshot(release_home)
        launcher = subprocess.Popen(['/usr/bin/python3', '-I', '-B', driver, 'release' if release else 'launch'], env=env,
                                    cwd=root if release else None,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        home = root / '.happyranch'
        try:
            yield root, auth, launcher, connection
        finally:
            if launcher.poll() is None:
                launcher.terminate()
            launcher.communicate(timeout=5)
            if auth.waiting:
                for _, pending in auth.waiting:
                    pending.return_dbus_error('org.freedesktop.PolicyKit1.Error.Cancelled', 'cancelled')
            if (home / 'daemon.pid').exists():
                stop_child(root)
            if (root / 'watcher').exists():
                eventually((root / 'watch-exit').exists, 5)
                if not (root / 'watch-failure').exists():
                    assert (root / 'watch-exit').read_text() == '0'
            if release:
                eventually(lambda: (root / 'helper-exit').exists() or (root / 'bootstrap-timeout').exists(), 6)
                assert not (root / 'bootstrap-timeout').exists(), 'staged entry blocked before release bootstrap'
            elif (root / 'helper').exists():
                eventually((root / 'helper-exit').exists, 5)
            assert before == snapshot(release_home)
            assert not list((stage / 'var/lib/happyranch-remote-access').iterdir())


@contextmanager
def stopping(root: Path) -> Iterator:
    pid = int((root / '.happyranch/daemon.pid').read_text())
    with os.fdopen(os.pidfd_open(pid), 'rb') as fd:
        assert b'--source-home-v1' in Path(f'/proc/{pid}/cmdline').read_bytes()
        signal.pidfd_send_signal(fd.fileno(), signal.SIGTERM)
        try:
            yield fd
        finally:
            assert select.select([fd], [], [], 10)[0]


def stop_child(root: Path) -> None:
    with stopping(root):
        pass


@contextmanager
def draining(root: Path) -> Iterator:
    from scripts.test_remote_access_helper import eventually
    home = root / '.happyranch'
    assert direct(home) == (401, 401, 200)
    port = int((home / 'daemon.port').read_text())

    def refused() -> bool:
        with socket.socket() as probe:
            probe.settimeout(.2)
            return probe.connect_ex(('127.0.0.1', port)) == errno.ECONNREFUSED

    with stopping(root) as pidfd:
        eventually(refused, 2)
        assert not select.select([pidfd], [], [], 0)[0]
        yield
        assert not select.select([pidfd], [], [], 0)[0], 'observation missed live drain'


class Companion(unittest.TestCase):
    def test_release(self) -> None:
        for case in ('intact', 'fifo', 'no-manifest', 'unsafe', 'link', 'oversize', 'invalid', 'missing', 'partial', 'mixed'):
            with self.subTest(case=case), cold(release=case) as (root, auth, client, _):
                client.communicate(timeout=12)
                self.assertFalse((root / 'executed').exists(), 'unverified service ran')
                self.assertEqual(client.returncode, 0, 'release dispatch or Source1 isolation')
                self.assertEqual((root / 'data-open').exists(), case in ('intact', 'invalid', 'missing', 'partial', 'mixed'))
                self.assertFalse(auth.calls)

    def test_mounts(self) -> None:
        from scripts.test_remote_access_helper import eventually
        for case in ('ro', 'unknown', 'change', 'rw'):
            with self.subTest(case=case), cold(mount=case) as (root, auth, launcher, _):
                auth.mode = 'deny'
                launcher.communicate(timeout=30)
                self.assertEqual(len(auth.calls), int(case == 'rw'))
                self.assertEqual((root / '.happyranch/daemon.pid').exists(), case in ('change', 'rw'))
                self.assertFalse((root / 'watcher').exists())
                self.assertFalse(list((root / 'stage/run/happyranch-connector').iterdir()))
                if case != 'rw':
                    eventually((root / 'helper-exit').exists, 3)
                else:
                    paths = (root / 'mounts').read_text().splitlines()
                    self.assertEqual(len(set(paths)), 6)
                    self.assertGreaterEqual(paths.count('/run/happyranch-connector'), 2)

    def test_consent_loss(self) -> None:
        from scripts.test_remote_access_helper import eventually, Gio, GLib
        from runtime.remote_access import source_launcher as client
        for delayed in (True, False):
            for channel in (False, True):
                with self.subTest(delayed=delayed, channel=channel), cold(delay=delayed) as (root, auth, launcher, bus):
                    auth.mode = 'delay'
                    auth.cancel_fails = channel and not delayed
                    auth.hold_cancel = not channel and not delayed
                    eventually(lambda: (root / 'queued').exists() if delayed else bool(auth.waiting), 25)
                    if channel:
                        (root / 'disconnect').touch()
                        eventually((root / 'disconnected').exists)
                    else:
                        stop_child(root)
                    if delayed:
                        (root / 'resume').touch()
                        eventually(lambda: auth.calls or launcher.poll() is not None)
                        self.assertFalse(bool(auth.calls), 'prompt dispatched for lost proof')
                    else:
                        eventually(lambda: auth.cancels, 2)
                        self.assertEqual(auth.cancels, [auth.calls[0][-1]])
                        owner, = client._call(bus, 'GetNameOwner')

                        def busy() -> None:
                            with self.assertRaises(GLib.Error) as error:
                                bus.call_sync(owner, '/ai/happyranch/RemoteAccess1', client.BUS, 'Enable',
                                              None, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
                            self.assertIn('busy', Gio.DBusError.get_remote_error(error.exception))

                        busy()
                        self.assertIsNone(launcher.poll())
                        if channel:
                            auth.grant()  # Failed cancellation, terminal late grant.
                        else:
                            auth.ack.return_value(GLib.Variant('()', ()))
                    launcher.communicate(timeout=5)
                    self.assertEqual(launcher.returncode, 1)
                    if auth.hold_cancel:
                        # The acknowledgement alone settled attempt one. Deliver
                        # its authorization reply during a new resident prompt.
                        with subprocess.Popen(['/usr/bin/python3', '-I', '-B', root / 'driver.py', 'launch'],
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as second:
                            try:
                                eventually(lambda: len(auth.waiting) == 2, 25)
                                self.assertEqual(client._call(bus, 'GetNameOwner'), (owner,))
                                auth.grant()
                                busy()
                                self.assertIsNone(second.poll())
                                _, current = auth.waiting.pop()
                                current.return_dbus_error('org.freedesktop.PolicyKit1.Error.Cancelled', 'denied')
                                second.communicate(timeout=5)
                                self.assertEqual(second.returncode, 1)
                            finally:
                                if second.poll() is None:
                                    second.terminate()
                    eventually((root / 'helper-exit').exists, 5)
                    self.assertFalse((root / 'watcher').exists())
                    if channel:
                        self.assertEqual(direct(root / '.happyranch'), (401, 401, 200))

    def test_drain_consent(self) -> None:
        from scripts.test_remote_access_helper import eventually, Gio, GLib
        from runtime.remote_access import source_launcher as client
        for delayed in (True, False):
            with self.subTest(delayed=delayed), cold(delay=delayed, slow=True) as (root, auth, launcher, bus):
                auth.mode = 'delay'
                auth.hold_cancel = True
                eventually(lambda: (root / 'queued').exists() if delayed else bool(auth.waiting), 25)
                with draining(root):
                    if delayed:
                        (root / 'resume').touch()
                        eventually(lambda: auth.calls or launcher.poll() is not None)
                        self.assertFalse(bool(auth.calls), 'prompt during listener drain')
                    else:
                        eventually(lambda: auth.cancels, 2)
                        self.assertEqual(auth.cancels, [auth.calls[0][-1]])
                        owner, = client._call(bus, 'GetNameOwner')
                        with self.assertRaises(GLib.Error) as error:
                            bus.call_sync(owner, '/ai/happyranch/RemoteAccess1', client.BUS, 'Enable',
                                          None, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
                        self.assertIn('busy', Gio.DBusError.get_remote_error(error.exception))
                        self.assertIsNone(launcher.poll())
                        auth.grant()  # Terminal grant after loss, before the cancellation ack.
                    out, err = launcher.communicate(timeout=2)
                    self.assertEqual(launcher.returncode, 1)
                    self.assertFalse(out)
                    self.assertIn(b'authorization or handoff unconfirmed', err)
                    if not delayed:
                        auth.ack.return_value(GLib.Variant('()', ()))
                eventually((root / 'helper-exit').exists, 5)
                self.assertEqual((root / 'replies').read_text().splitlines(), [client.BUS + '.Error.unavailable'])
                self.assertEqual(len(auth.calls), int(not delayed))
                self.assertEqual(len(auth.cancels), int(not delayed))
                self.assertFalse((root / 'watcher').exists())

    def retry(self, root: Path, auth: Any) -> None:
        from scripts.test_remote_access_helper import eventually
        original = (root / '.happyranch/daemon.pid').read_text()
        if (root / 'slow').exists():
            with draining(root):
                eventually((root / 'refused').exists, 2)
                self.assertFalse((root / 'drained').exists() or (root / 'watch-exit').exists())
            self.assertTrue((root / 'drained').exists())
            (root / 'slow').unlink()
        else:
            stop_child(root)
        eventually(lambda: (root / 'watch-exit').exists() and (root / 'helper-exit').exists(), 8)
        self.assertEqual((root / 'watch-exit').read_text(), '0', 'failed watcher blocks fresh launch')
        self.assertFalse((root / 'early-exit').exists(), 'watcher retired before daemon exit')
        self.relaunch(root, auth, original)

    def relaunch(self, root: Path, auth: Any, original: str) -> None:
        from scripts.test_remote_access_helper import eventually
        pid = root / '.happyranch/daemon.pid'
        self.assertFalse(pid.exists())
        for name in ('helper-exit', 'holding', 'pause', 'resume', 'read', 'read-ok', 'cut', 'packets'):
            (root / name).unlink(missing_ok=True)
        result = subprocess.run(['/usr/bin/python3', '-I', '-B', root / 'driver.py', 'launch'],
                                capture_output=True, timeout=35)
        self.assertEqual((result.returncode, result.stdout), (1, b''))
        self.assertEqual(result.stderr.strip(), b'Local daemon ready. Home refused (activation unavailable in this version).')
        self.assertEqual((root / 'inventory-row').read_text(), 'inactive dead')
        self.assertNotEqual(pid.read_text(), original)
        eventually((root / 'holding').exists)
        self.assertEqual(len(auth.calls), 2)
        self.assertNotEqual(auth.calls[0][-1], auth.calls[1][-1])
        operation = auth.calls[1][-1]
        self.assertEqual((root / 'packets').read_text().splitlines(), ['A ' + operation, 'T ' + operation])
        stop_child(root)
        eventually((root / 'watch-exit').exists, 6)
        self.assertEqual((root / 'watch-exit').read_text(), '0')

    def test_challenge_drain(self) -> None:
        self.receive_drain('challenge', False)

    def test_commit_drain(self) -> None:
        self.receive_drain('commit', False)

    def test_slow_commit_drain(self) -> None:
        self.receive_drain('commit', True)

    def test_manifest_drain(self) -> None:
        self.receive_drain('manifest', False)

    def test_slow_manifest_drain(self) -> None:
        self.receive_drain('manifest', True)

    def receive_drain(self, cut: str, slow: bool) -> None:
        from scripts.test_remote_access_helper import eventually
        from runtime.remote_access import source_launcher as client
        with cold(cut=cut, slow=slow) as (root, auth, launcher, bus):
            eventually((root / 'paused').exists, 25)
            request, = auth.calls
            original = (root / '.happyranch/daemon.pid').read_text()
            expected = [] if cut == 'challenge' else ['A ' + request[-1]]
            if expected:
                self.assertEqual((root / 'packets').read_text().splitlines(), expected)
            self.assertEqual((root / 'paused').read_text(), request[-1] if expected else '')

            def denied() -> None:
                packets = root / 'packets'
                self.assertEqual(packets.read_text().splitlines() if packets.exists() else [], expected)
                self.assertEqual((root / 'replies').read_text().splitlines(), [client.BUS + '.Error.unavailable'])
                self.assertFalse((root / 'holding').exists() or (root / 'read-ok').exists())
                self.assertEqual(len(auth.calls), 1)

            with draining(root):
                (root / 'read').touch()
                (root / 'resume').touch()
                out, err = launcher.communicate(timeout=2)
                self.assertEqual((launcher.returncode, out), (1, b''))
                self.assertIn(b'authorization or handoff unconfirmed', err)
                self.assertTrue((root / 'peer-eof').exists() and (root / 'slot-free').exists())
                audit = root / 'stage/var/lib/happyranch-remote-access'
                with ExitStack() as locks:
                    for path in (audit, audit.parent):
                        fd = os.open(path, os.O_DIRECTORY)
                        locks.callback(os.close, fd)
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                denied()
                self.assertFalse((root / 'watch-exit').exists())
            eventually(lambda: (root / 'watch-exit').exists() and (root / 'helper-exit').exists(), 6)
            self.assertEqual((root / 'watch-exit').read_text(), '0')
            self.assertFalse((root / 'early-exit').exists())
            self.assertEqual(client._call(bus, 'NameHasOwner'), (False,))
            denied()
            if slow:
                self.assertTrue((root / 'drained').exists())
                (root / 'slow').unlink()
            self.relaunch(root, auth, original)

    def test_receipt_expiry(self) -> None:
        from scripts.test_remote_access_helper import eventually
        from runtime.remote_access import source_launcher as client
        with cold(cut='expiry') as (root, auth, launcher, _):
            out, err = launcher.communicate(timeout=35)
            request, = auth.calls
            self.assertEqual((root / 'committed').read_text(), request[-1])
            self.assertTrue((root / 'expired').exists())
            self.assertEqual((root / 'packets').read_text().splitlines(), ['A ' + request[-1]])
            self.assertEqual((launcher.returncode, out), (1, b''))
            self.assertIn(b'authorization or handoff unconfirmed', err)
            eventually(lambda: (root / 'watch-exit').exists() and (root / 'helper-exit').exists(), 6)
            self.assertEqual((root / 'watch-exit').read_text(), '1')
            self.assertEqual((root / 'replies').read_text().splitlines(), [client.BUS + '.Error.unavailable'])
            self.assertFalse((root / 'holding').exists())
            self.assertEqual(direct(root / '.happyranch'), (401, 401, 200))
            stop_child(root)
            (root / 'helper-exit').unlink()
            result = subprocess.run(['/usr/bin/python3', '-I', '-B', root / 'driver.py', 'launch'],
                                    capture_output=True, timeout=35)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b'No local launch attempted', result.stderr)
            self.assertEqual((root / 'inventory-row').read_text(), 'failed failed')
            self.assertFalse((root / '.happyranch/daemon.pid').exists())
            self.assertEqual(len(auth.calls), 1)

    def test_incomplete(self) -> None:
        with cold(complete=False) as (root, auth, launcher, _):
            out, err = launcher.communicate(timeout=20)
            self.assertEqual(launcher.returncode, 1)
            self.assertTrue((root / 'helper').exists())
            self.assertIn(b'No local launch attempted', err)
            self.assertFalse(out or auth.calls or (root / '.happyranch/daemon.pid').exists()
                             or (root / 'watcher').exists())

    def test_transfer(self) -> None:
        for slow in (False, True):
            with self.subTest(slow=slow):
                self.transfer(slow)

    def test_manifest_serving(self) -> None:
        self.transfer(True, cut='manifest')

    def transfer(self, slow: bool, *, cut: str = '') -> None:
        with cold(slow=slow, cut=cut) as (root, auth, launcher, connection):
            from scripts.test_remote_access_helper import eventually
            from runtime.remote_access import source_launcher as client
            if cut:
                eventually((root / 'paused').exists, 25)
                request, = auth.calls
                operation = request[-1]
                self.assertEqual((root / 'paused').read_text(), operation)
                self.assertEqual((root / 'packets').read_text().splitlines(), ['A ' + operation])
                (root / 'resume').touch()
            out, err = launcher.communicate(timeout=35)
            if cut:
                self.assertEqual((root / 'packets').read_text().splitlines(), ['A ' + operation, 'T ' + operation])
                self.assertEqual((root / 'replies').read_text().splitlines(), ['success'])
            self.assertEqual(launcher.returncode, 1)
            self.assertEqual(err.strip(), b'Local daemon ready. Home refused (activation unavailable in this version).')
            self.assertFalse(out)
            self.assertNotIn((root / '.happyranch/daemon.token').read_bytes().strip(), err)
            request, = auth.calls
            self.assertEqual(request[1:4], ('ai.happyranch.remote-access.enable-source', {}, 1))
            self.assertTrue(request[4])
            eventually((root / 'helper-exit').exists, 5)
            self.assertEqual(client._call(connection, 'NameHasOwner'), (False,))
            self.assertTrue((root / 'holding').exists())
            self.assertFalse((root / 'watch-failure').exists())
            (root / 'read').touch()
            eventually((root / 'read-ok').exists, 5)
            self.assertFalse((root / 'watch-exit').exists())
            self.assertEqual(direct(root / '.happyranch'), (401, 401, 200))
            self.retry(root, auth)
        self.assertTrue(auth.calls and not auth.cancels)

    def test_watcher_loss(self) -> None:
        with cold() as (root, auth, launcher, _):
            from scripts.test_remote_access_helper import eventually
            out, err = launcher.communicate(timeout=35)
            self.assertEqual(launcher.returncode, 1)
            self.assertIn(b'Local daemon ready.', err)
            self.assertFalse(out)
            eventually((root / 'holding').exists)
            eventually((root / 'helper-exit').exists, 5)
            pid = int((root / 'watcher').read_text())
            with os.fdopen(os.pidfd_open(pid), 'rb') as fd:
                command = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
                self.assertEqual(command[-3:-1], [os.fsencode(root / 'driver.py'), b'watcher'])
                signal.pidfd_send_signal(fd.fileno(), signal.SIGKILL)
                self.assertTrue(select.select([fd], [], [], 5)[0])
            (root / 'holding').unlink()
            (root / 'read').touch()
            # A later start cannot recover the channel, even with a healthy
            # same-port daemon and the previous package still present.
            result = subprocess.run(['/usr/bin/python3', '-I', '-B', root / 'driver.py', 'watcher'],
                                    env={'HOME': str(root)}, cwd='/', timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertEqual((root / 'watch-failure').read_text(), 'ConnectionRefusedError')
            self.assertFalse((root / 'holding').exists() or (root / 'read-ok').exists())
            self.assertEqual(len(auth.calls), 1)
            self.assertEqual(direct(root / '.happyranch'), (401, 401, 200))

    def test_precommit_loss(self) -> None:
        with cold() as (root, auth, launcher, connection):
            from scripts.test_remote_access_helper import eventually
            (root / 'pause').touch()
            eventually((root / 'after-ack').exists, 25)
            self.assertEqual(len(auth.calls), 1)
            launcher.terminate()
            launcher.communicate(timeout=5)
            (root / 'resume').touch()
            eventually((root / 'watch-exit').exists, 5)
            self.assertFalse((root / 'holding').exists())
            self.assertEqual(direct(root / '.happyranch'), (401, 401, 200))
            self.retry(root, auth)

    def test_denied(self) -> None:
        with cold() as (root, auth, launcher, _):
            auth.mode = 'deny'
            out, err = launcher.communicate(timeout=30)
            self.assertEqual(launcher.returncode, 1)
            self.assertIn(b'Home refused', err)
            self.assertEqual(len(auth.calls), 1)
            self.assertFalse(out or (root / 'watcher').exists())
            self.assertEqual(direct(root / '.happyranch'), (401, 401, 200))

    def test_cancel(self) -> None:
        with cold() as (root, auth, launcher, connection):
            from scripts.test_remote_access_helper import eventually, Gio, GLib
            from runtime.remote_access import source_launcher as client
            auth.mode = 'delay'
            eventually(lambda: bool(auth.waiting), 25)
            owner, = client._call(connection, 'GetNameOwner')
            for name in ('Enable', 'Verify', 'Arm'):
                with self.assertRaises(GLib.Error):
                    client._call(connection, name, owner)
            with open(os.devnull, 'rb') as harmless:
                fds = Gio.UnixFDList.new()
                fds.append(harmless.fileno())
                for args, handles in ((GLib.Variant('(s)', ('extra',)), None), (None, fds)):
                    with self.assertRaises(GLib.Error) as error:
                        connection.call_with_unix_fd_list_sync(owner, client.OBJECT, client.INTERFACE,
                            'Enable', args, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, handles, None)
                    self.assertIn('invalid_request', Gio.DBusError.get_remote_error(error.exception))
            with self.assertRaises(GLib.Error) as error:
                connection.call_sync(owner, '/ai/happyranch/RemoteAccess1', client.BUS, 'Enable',
                                     None, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
            self.assertIn('busy', Gio.DBusError.get_remote_error(error.exception))
            self.assertEqual(len(auth.calls), 1)
            self.assertEqual(direct(root / '.happyranch'), (401, 401, 200))
            launcher.terminate()
            launcher.communicate(timeout=5)
            eventually(lambda: auth.cancels == [auth.calls[0][-1]])
            eventually((root / 'helper-exit').exists, 5)
            self.assertFalse((root / 'watcher').exists())
            self.assertEqual(direct(root / '.happyranch'), (401, 401, 200))
