"""L/F. Private bus activation and real processes from an extracted Linux package."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import hashlib
import inspect
import json
import os
from pathlib import Path
import runpy
import select
import signal
import subprocess
import unittest
import uuid
from typing import Iterator

from scripts.test_source_home import venue, direct, snapshot

# Isolated system-Python bootstrap only. Map the native manager, passwd,
# desktop and root identities in the private fixture. No host bus or units.
DRIVER = r'''
import hashlib, importlib.util, os, runpy, socket, struct, subprocess, sys, time, types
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
def load(path):
    spec = importlib.util.spec_from_file_location('fixture_' + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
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
    class Socket(socket.socket):
        def recv(self, *args):
            value = super().recv(*args)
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
            subprocess.Popen(['/usr/bin/python3','-I','-B',__file__,'watcher'], cwd='/', env={'HOME':str(root)},
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True)
            return ''
        if args[0] == '/usr/bin/dpkg-query':
            return 'happyranch installed 0.1.0-1'
        return native(*args)
    inv._query = query
    return w
if mode == 'watcher':
    w = configure(load(here / 'source_watcher.py'))
    w._boot_build = w.build()
    w.os = types.SimpleNamespace(**{**vars(os), 'geteuid': lambda: 0, 'getppid': lambda: 1})
    try:
        w.watch()
    except Exception as error:
        (root / 'watch-failure').write_text(type(error).__name__)
    finally:
        (root / 'watch-exit').touch()
    raise SystemExit()
module = load(here / 'remote_access_helper.py')
service = module._source_service
installed = service._installed
service._installed = lambda: configure(installed())
service._desktop = lambda connection, user, pid: 'active-local' if user == uid else None
def launcher(pid, module):
    assert (root / 'driver.py').as_posix().encode() in Path(f'/proc/{pid}/cmdline').read_bytes()
service._launcher = launcher
module._source_build = hashlib.sha256((prefix / 'source-home-manifest.json').read_bytes()).digest()
connection = connect()
helper = module.RemoteAccessHelper(connection)
read_uid = helper._uid
helper._uid = lambda owner: 0 if owner == helper.authority.get_name_owner() else read_uid(owner)
helper.audit = module._home_audit.HomeAudit(root / 'stage/var/lib/happyranch-remote-access/home-audit.jsonl',
                                          uid=uid, gid=os.getgid())
module.IDLE_SECONDS = 1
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
    time.sleep(25)
'''


@contextmanager
def cold(*, complete: bool = True) -> Iterator:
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
        driver = root / 'driver.py'
        driver.write_text(inspect.getsource(native) + DRIVER)
        label = uuid.uuid4().hex
        (root / 'label').write_text(label)
        services = root / 'services'
        services.mkdir()
        (services / (client.BUS + '.service')).write_text(
            f'[D-BUS Service]\nName={client.BUS}\nExec=/usr/bin/python3 -I -B {driver} helper\n')
        config = root / 'cold.conf'
        config.write_text('<busconfig><type>session</type><apparmor mode="disabled"/>'
            f'<listen>unix:abstract=hr-cold-{label}</listen><servicedir>{services}</servicedir>'
            '<auth>EXTERNAL</auth><policy context="default"><allow own="*"/>'
            '<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>')
        daemon = subprocess.Popen(['/usr/bin/dbus-daemon', '--config-file=' + str(config),
                                   '--print-address', '--nofork'], stdout=subprocess.PIPE, text=True)
        stack.callback(daemon.communicate, timeout=3)
        stack.callback(daemon.terminate)
        address = daemon.stdout.readline().strip()
        assert address.startswith('unix:abstract=hr-cold-')
        (root / 'address').write_text(address)
        connection = connect(address)
        stack.callback(connection.close_sync, None)
        auth = Authority(connection)
        assert client._call(connection, 'NameHasOwner') == (False,)
        release = root / '.local/share/happyranch'
        before = snapshot(release)
        launcher = subprocess.Popen(['/usr/bin/python3', '-I', '-B', driver, 'launch'], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        home = root / '.happyranch'
        try:
            yield root, auth, launcher, connection
        finally:
            if launcher.poll() is None:
                launcher.terminate()
            launcher.communicate(timeout=5)
            if (home / 'daemon.pid').exists():
                pid = int((home / 'daemon.pid').read_text())
                with os.fdopen(os.pidfd_open(pid), 'rb') as fd:
                    assert b'--source-home-v1' in Path(f'/proc/{pid}/cmdline').read_bytes()
                    signal.pidfd_send_signal(fd.fileno(), signal.SIGTERM)
                    assert select.select([fd], [], [], 10)[0]
            if (root / 'watcher').exists():
                eventually((root / 'watch-exit').exists, 5)
            if (root / 'helper').exists():
                eventually((root / 'helper-exit').exists, 5)
            assert before == snapshot(release)
            assert not list((stage / 'var/lib/happyranch-remote-access').iterdir())


class Companion(unittest.TestCase):
    def test_incomplete(self) -> None:
        with cold(complete=False) as (root, auth, launcher, _):
            out, err = launcher.communicate(timeout=20)
            self.assertEqual(launcher.returncode, 1)
            self.assertTrue((root / 'helper').exists())
            self.assertIn(b'No local launch attempted', err)
            self.assertFalse(out or auth.calls or (root / '.happyranch/daemon.pid').exists()
                             or (root / 'watcher').exists())

    def test_transfer(self) -> None:
        with cold() as (root, auth, launcher, connection):
            from scripts.test_remote_access_helper import eventually
            from runtime.remote_access import source_launcher as client
            out, err = launcher.communicate(timeout=35)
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
            subprocess.run(['/usr/bin/python3', '-I', '-B', root / 'driver.py', 'watcher'],
                           env={'HOME': str(root)}, cwd='/', check=True, timeout=5)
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
