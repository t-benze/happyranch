"""E2b in the existing E1b temp-root/fake-native/AF_UNIX observation venue."""
from __future__ import annotations

import fcntl
import hashlib
import inspect
import io
import json
import os
import socket
import stat
import threading
import time
import ssl
import subprocess
import sys
from contextlib import contextmanager, ExitStack
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

from runtime.remote_access import home_activation_backend as h, home_activation_owner as adapters
from runtime.remote_access.home_activation import ACTIVATION_PATH, MEMBER_PATHS, OWNED_LINK, OWNED_LINK_TARGET, HomeActivationError, HomeActivationReceipt, HomeActivationStore
from runtime.remote_access.home_activation_coordinator import ActivationRefused
from runtime.remote_access.home_activation_txn import EFFECTS, TRANSACTION_PATH, Effect, HomeActivationTransactionStore
from runtime.remote_access.home_admin import HeadscaleNode, HeadscaleUser
from runtime.remote_access.home_unit_gate import HomeUnitGate, HomeUnitGateError
from runtime.remote_access.installer import InstallerError, managed_units
from runtime.remote_access.service_manager import SystemdServiceManager
from runtime.remote_access.systemd_unit import render_headscale_unit
from scripts.test_home_activation_owner import consumed, venue as owner_venue
from scripts.test_home_live_config import venue as live_venue
from scripts.test_home_activation_txn import Crash, Venue, put
from scripts.test_home_observer import reply
from scripts.test_installer_token_custody import Fixture, home_publication_setup, home_unit_writes, staged_inventory

SIDECAR = "/etc/systemd/system/happyranch-tsnet-sidecar.service"


@pytest.fixture
def composition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Real installer/activation owners; simulated NSS, native/LAN/materializer.

    The systemd simulation alone creates service directories and live state in
    its own namespace. Helper writes remain separately observable for B8.
    """
    from scripts.test_headscale_custody import KernelDump
    from scripts.test_home_activation_owner import Admin
    from runtime.remote_access import installer, policy_renew_units as policy
    from runtime.remote_access.home_minter import CreationWindow
    from runtime.remote_access.invite_issuer import MintedKey

    # Existing lifecycle cases have no host firewall. F3 cases replace only
    # this native observation with their isolated UFW worker below.
    from runtime.remote_access import home_firewall, host_firewall
    monkeypatch.setattr(home_firewall, 'host_firewall', SimpleNamespace(
        observe_ufw=lambda **kw: host_firewall.UFWObservation('unknown', 'absent')))
    fixture = Fixture(tmp_path, monkeypatch)
    for name in ('connector.json', 'sidecar.json', 'policy.json', 'enrollment.key'):
        (fixture.inputs / name).unlink()
    fixture.inputs.rmdir()
    real_socket = socket.socket
    head = home_publication_setup(fixture, monkeypatch)
    monkeypatch.setattr(socket, 'socket', lambda *args, **kw:
        KernelDump(head, args) if args[0] == socket.AF_NETLINK else real_socket(*args, **kw))
    io = fixture.installer
    (fixture.root / 'run').mkdir(mode=0o755)
    v = SimpleNamespace(root=fixture.root, fixture=fixture, head=head, io=io,
        path=lambda path: fixture.root / path.lstrip('/'), admin=Admin(), states={},
        calls=[], mints=[], writes=[], systemd_writes=[], observers=ExitStack(), thread_factory=threading.Thread,
        service_present=False, account_creations=[], track_systemd_paths=False, systemd_paths=set())
    lookup_user, lookup_group = io._lookup_user, io._lookup_group
    def user(name: str) -> Any:
        if name == 'happyranch' and not v.service_present: raise KeyError(name)
        return lookup_user(name)
    def group(name: str) -> Any:
        if name == 'happyranch' and not v.service_present: raise KeyError(name)
        return lookup_group(name)
    io._lookup_user, io._lookup_group = user, group
    v.receipts = HomeActivationStore(root=v.root, root_owner=io.root_owner)
    v.transactions = HomeActivationTransactionStore(root=v.root, root_owner=io.root_owner)
    v.lifecycle = h.HelperLifecycleBackend(io)
    monkeypatch.setattr(h.os, 'geteuid', lambda: 0)
    monkeypatch.setattr(h, 'bootstrap_owner', lambda uid: SimpleNamespace(uid=os.getuid(), data_home=fixture.home))
    monkeypatch.setattr(h.pwd, 'getpwall', lambda: [SimpleNamespace(pw_uid=os.getuid(), pw_name=fixture.user)])
    # Installed read-only package artifacts, including the existing P1 units.
    package = v.root / 'package'
    package.mkdir(mode=0o755)
    put(package / 'route_policy.json', Path(installer.__file__).with_name('route_policy.json').read_bytes(), 0o644)
    monkeypatch.setattr(installer, '__file__', str(package / 'installer.py'))
    for name, render in ((policy.SERVICE_NAME, policy.render_service), (policy.TIMER_NAME, policy.render_timer)):
        put(v.path('/usr/lib/systemd/system/' + name), render().encode(), 0o644)
    for directory in ('usr', 'usr/lib', 'usr/lib/systemd', 'usr/lib/systemd/system'):
        v.path('/' + directory).chmod(0o755)
    v.admin.nodes = ()
    v.admin.list_nodes = lambda **kw: v.admin.nodes
    monkeypatch.setattr(adapters.home_admin, 'RootHeadscaleAdminOperations', lambda: v.admin)
    monkeypatch.setattr(adapters.VerifierClient, 'resolve', lambda self: 12345)
    monkeypatch.setattr(adapters.home_admin, 'read_local_node_window', lambda *a, **kw: v.admin.window)
    def mint(operation_id: str, expires_at: datetime, **kw: Any) -> MintedKey:
        assert_locked(v)
        now = datetime.now(timezone.utc)
        v.mints.append(operation_id)
        v.admin.window = CreationWindow(now, expires_at)
        v.admin.key = replace(v.admin.key, key=f'{len(v.mints):048x}', used=False,
                              created_at=now, expiration=expires_at)
        return MintedKey(v.admin.key.key, expires_at)
    monkeypatch.setattr(adapters.home_admin, 'mint_local_node', mint)
    links = {
        adapters._HEADSCALE: OWNED_LINK,
        adapters._TARGET: '/etc/systemd/system/multi-user.target.wants/' + adapters._TARGET,
        'happyranch-release-verifier.socket': '/etc/systemd/system/happyranch-managed.target.wants/happyranch-release-verifier.socket',
        policy.TIMER_NAME: '/etc/systemd/system/happyranch-managed.target.wants/' + policy.TIMER_NAME,
    }
    def run(args: list[str], **kw: Any) -> tuple[int, str]:
        if args[0] == 'useradd' and args[-1] == 'happyranch':
            v.account_creations.append(args)
            v.service_present = True
            return 0, ''
        if args[0] != 'systemctl':
            code, output = head.run(args, **kw)
            if args[0].endswith('happyranch-home-ca'):
                raw = json.loads(output)
                raw['ca_fingerprint'] = hashlib.sha256(ssl.PEM_cert_to_DER_cert(head.ca_pem.decode())).hexdigest()
                output = json.dumps(raw) + '\n'
            return code, output
        verb = args[1]
        name = args[2] if len(args) > 2 else None
        if verb == 'show':
            path = v.path('/usr/lib/systemd/system/' + name) if name in (policy.SERVICE_NAME, policy.TIMER_NAME) else v.path('/etc/systemd/system/' + name)
            state = v.states.get(name, 'inactive')
            props = dict(Id=name, Names=name, FragmentPath=str(path) if path.exists() else '',
                DropInPaths='', NeedDaemonReload='no', LoadState='loaded' if path.exists() else 'not-found',
                ActiveState=state, SubState=('waiting' if name == policy.TIMER_NAME else 'running') if state == 'active' else ('failed' if state == 'failed' else 'dead'), Job='',
                MainPID=str(os.getpid()) if state == 'active' else '0', ControlPID='0', ControlGroup='',
                User='happyranch-headscale' if name == adapters._HEADSCALE else 'happyranch',
                Group='happyranch-headscale' if name == adapters._HEADSCALE else 'happyranch',
                DynamicUser='no', Unit=policy.SERVICE_NAME, Result='success', UnitFileState='enabled')
            # Match systemd's per-type property shape, including omissions.
            if not name.endswith('.service'):
                props.pop('MainPID')
            if not name.endswith(('.service', '.socket')):
                props.pop('ControlPID')
                props.pop('ControlGroup')
            return 0, '\n'.join(f'{key}={props[key]}' for key in
                (arg.split('=', 1)[1] for arg in args if arg.startswith('--property=')) if key in props)
        v.calls.append(args[1:])
        assert_locked(v)
        mark = len(v.writes)
        before_native = staged_inventory(v.fixture) if v.track_systemd_paths else {}
        try:
            if verb == 'enable' and name in links:
                link = v.path(links[name])
                link.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                if not link.is_symlink():
                    link.symlink_to(OWNED_LINK_TARGET if name == adapters._HEADSCALE else '../' + name)
            if verb == 'disable' and name in links:
                v.path(links[name]).unlink(missing_ok=True)
            if verb in ('stop', 'reset-failed'): v.states[name] = 'inactive'
            if verb == 'start':
                v.states[name] = 'active'
                if name == adapters._HEADSCALE:
                    for relative in ('var/lib/happyranch-headscale', 'run/happyranch-headscale'):
                        v.path('/' + relative).mkdir(mode=0o700, parents=True, exist_ok=True)
                    put(v.path('/var/lib/happyranch-headscale/db.sqlite'), b'synthetic native Headscale DB')
                if name == adapters._TARGET:
                    v.states.update({adapters._CONNECTOR: 'active', adapters._SIDECAR: 'active',
                                     'happyranch-release-verifier.socket': 'active'})
                    if v.path(links[policy.TIMER_NAME]).is_symlink():
                        v.states[policy.TIMER_NAME] = 'active'
                    v.path('/var/lib/happyranch-tsnet-sidecar').mkdir(mode=0o700, parents=True, exist_ok=True)
                    v.path('/run/happyranch-tsnet-sidecar').mkdir(mode=0o755, parents=True, exist_ok=True)
                    put(v.path('/run/happyranch-tsnet-sidecar/health.json'), b'{"backend":"Running"}\n', 0o644)
                    v.admin.key = replace(v.admin.key, used=True)
                    v.admin.nodes = (HeadscaleNode(1, HeadscaleUser(1, 'happyranch-node'), 'c' * 64, ('100.64.0.10',)),)
                    role = 'home-sidecar-' + v.receipts.current().home_id
                    marker = hashlib.sha256((role + '\x00https://control.happyranch.invalid:28443').encode()).hexdigest()
                    put(v.path('/var/lib/happyranch-tsnet-sidecar/credential.consumed'), (marker + '\n').encode())
                    v.observers.enter_context(observations(v))
        finally:
            v.systemd_writes.extend(v.writes[mark:])
            del v.writes[mark:]
            if v.track_systemd_paths:
                after_native = staged_inventory(v.fixture)
                v.systemd_paths.update(path for path in before_native.keys() | after_native.keys()
                                       if before_native.get(path) != after_native.get(path))
        return 0, ''
    io._run = run
    io.manager = SystemdServiceManager(system=True, run=run)
    try:
        yield v
    finally:
        v.observers.close()


def distinct_headscale_owner(v: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Model installed service custody at NSS/stat seams, without host chown."""
    owner = tuple(value + 100 for value in v.io.root_owner)
    monkeypatch.setattr(v.io, '_headscale_shape', lambda: owner)
    path = v.path('/var/lib/happyranch-remote-access/headscale-publication.json')
    record = json.loads(path.read_bytes())
    record.update(uid=owner[0], gid=owner[1])
    path.write_text(json.dumps(record))
    directory = str(v.path('/etc/happyranch/headscale'))
    original_stat, original_fstat = os.stat, os.fstat

    def metadata(value: Any, path: str) -> Any:
        if path == directory or path.startswith(directory + '/'):
            fields = {name: getattr(value, name) for name in dir(value) if name.startswith('st_')}
            return SimpleNamespace(**(fields | dict(st_uid=owner[0], st_gid=owner[1])))
        return value

    def fstat(fd: int) -> Any:
        return metadata(original_fstat(fd), os.readlink(f'/proc/self/fd/{fd}'))

    def stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        value = original_stat(path, *args, **kwargs)
        if isinstance(path, int):
            path = os.readlink(f'/proc/self/fd/{path}')
        elif not os.path.isabs(path):
            parent = kwargs.get('dir_fd')
            path = os.path.join(os.readlink(f'/proc/self/fd/{parent}') if parent is not None else os.getcwd(), path)
        return metadata(value, str(path))

    monkeypatch.setattr(os, 'stat', stat)
    monkeypatch.setattr(os, 'fstat', fstat)


@pytest.mark.parametrize('case,expected', [('current', 'current'), ('changed', 'changed'),
    ('multiple', 'failed'), ('no-route', 'failed'), ('missing', 'unknown'), ('corrupt', 'failed'),
    ('service-current', 'current'), ('service-changed', 'changed'), ('service-unsafe', 'failed')]
    + [(f'refresh-{phase}-{admission}', 'failed' if phase == 'owned' and admission == 'corrupt' else expected)
       for phase in ('committed', 'rolled_back', 'owned')
       for admission, expected in [('closed', 'uncertain'), ('corrupt', 'uncertain'),
            ('unsafe', 'failed'), ('marker-corrupt', 'failed'), ('holder-corrupt', 'failed'),
            ('running', 'refreshing'), ('reboot', 'uncertain'), ('boot-corrupt', 'failed'), ('maximum', 'uncertain'), ('unstable', 'failed')]]
    + [(f'refresh-{phase}-history', 'current' if phase == 'committed' else 'changed')
       for phase in ('committed', 'rolled_back')])
def test_address_status_readonly(composition: Any, monkeypatch: pytest.MonkeyPatch,
                                 case: str, expected: str, request: pytest.FixtureRequest) -> None:
    from runtime.remote_access import helper_generation, headscale_service
    v = composition
    if case.startswith('refresh-'):
        from runtime.remote_access import home_address_refresh as refresh, home_refresh_fence as fence
        v = request.getfixturevalue('refresh_composition')
        phase, admission = case.removeprefix('refresh-').split('-', 1)
        publishing = refresh.HomeAddressRefresh._fence
        verifying = refresh.HomeAddressRefresh._verify
        def cut(self: Any, *, opening: bool, receipt: Any) -> None:
            if (opening and self.record['phase'] == phase) or (phase == 'owned' and not opening):
                if phase == 'owned': publishing(self, opening=opening, receipt=receipt)
                raise Crash()
            publishing(self, opening=opening, receipt=receipt)
        def verify(self: Any, receipt: Any, *, old: bool) -> None:
            if phase == 'rolled_back' and not old: raise OSError('synthetic rollback')
            verifying(self, receipt, old=old)
        with monkeypatch.context() as fault:
            fault.setattr(refresh.HomeAddressRefresh, '_fence', cut)
            fault.setattr(refresh.HomeAddressRefresh, '_verify', verify)
            with pytest.raises(Crash): v.refresh_call()
        refresh._write_holder(v.io, dict(format='home-refresh-custody@1', owner='1' * 32,
            state='settled', record=refresh._holder_digest(v.io),
            boot_id='11111111-1111-4111-8111-111111111111'), expected=None)
        root = v.root / fence.DIRECTORY
        if admission == 'corrupt': (root / fence.RECORD).write_bytes(b'{')
        if admission == 'history':
            record = refresh.read_record(v.io)
            target = 'new' if phase == 'committed' else 'old'
            old_receipt = HomeActivationReceipt.parse(refresh._bytes(record['members'][ACTIVATION_PATH][target]))
            record['members'][ACTIVATION_PATH][target] = refresh._encode(replace(old_receipt,
                activation_generation=old_receipt.activation_generation + 10).to_bytes())
            v.path(refresh.PATH).write_bytes(refresh._json(record))
            refresh._write_holder(v.io, dict(refresh._holder_record(v.io), record=refresh._holder_digest(v.io)),
                                  expected=refresh._holder_record(v.io))
            (root / fence.RECORD).write_bytes(b'{')

        if admission == 'unsafe': (root / fence.RECORD).chmod(0o666)
        if admission == 'marker-corrupt': (root.parent / fence.MARKER).write_bytes(b'foreign')
        if admission == 'maximum':
            record = refresh.read_record(v.io)
            # Saturate the existing 64KiB journal budget and every fixed temp
            # within its producer's bound, using known member prefixes only.
            member = record['members'][refresh._SIDECAR]
            slack = 65536 - len(refresh._json(record))
            member['old'] = refresh._encode(refresh._bytes(member['old']) + b' ' * (slack * 3 // 4 - 4))
            raw = refresh._json(record)
            v.path(refresh.PATH).write_bytes(raw + b' ' * (65536 - len(raw)))
            for name, bound in ((refresh.NAME, 65536), (refresh._HOLDER_NAME, 4096)):
                put(v.path('/' + refresh.DIRECTORY + '/.' + name + '.pending'), b' ' * bound, 0o600)
            for path, item in record['members'].items():
                relative, name = path.rsplit('/', 1)
                put(v.path(relative + '/.refresh-' + record['operation_id'] + '-' + name),
                    refresh._bytes(item['old']), item['mode'])
            refresh._write_holder(v.io, dict(refresh._holder_record(v.io), record=refresh._holder_digest(v.io)),
                                  expected=refresh._holder_record(v.io))
            put(root / ('.' + fence.RECORD + '.pending'), b' ' * 1024, 0o644)
            put(root.parent / ('.' + fence.MARKER + '.pending'), fence._REQUIRED[:-1], 0o644)
        if admission == 'unstable':
            native_reader = refresh._holder_record
            reads = []
            def changed(io: Any) -> Any:
                value = native_reader(io)
                reads.append(True)
                return value if len(reads) == 1 else dict(value, owner='f' * 32)
            monkeypatch.setattr(refresh, '_holder_record', changed)
        holder = v.path('/' + refresh.DIRECTORY + '/' + refresh._HOLDER_NAME)
        if admission == 'holder-corrupt': holder.write_bytes(b'{}')
        if admission in ('running', 'reboot', 'boot-corrupt'):
            value = json.loads(holder.read_bytes())
            value['state'] = 'running'
            holder.write_bytes(refresh._json(value))
            if admission == 'reboot': v.path('/proc/sys/kernel/random/boot_id').write_text('22222222-2222-4222-8222-222222222222\n')
            if admission == 'boot-corrupt': v.path('/proc/sys/kernel/random/boot_id').write_text('invalid\n')
    elif case != 'missing':
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
        v.io.prepare_headscale()
    if case.startswith('service-'):
        distinct_headscale_owner(v, monkeypatch)
    if case in ('changed', 'service-changed'):
        v.head.dial_ip = '192.168.1.41'
    if case == 'service-unsafe':
        v.path('/etc/happyranch/headscale').chmod(0o755)
    if case in ('multiple', 'no-route'):
        interfaces, routes = headscale_service.collect_lan_inventory()
        monkeypatch.setattr(headscale_service, 'collect_lan_inventory',
            lambda: (interfaces, routes * 2 if case == 'multiple' else ()))
    if case == 'corrupt':
        v.path('/var/lib/happyranch-remote-access/headscale-publication.json').write_bytes(b'{}')
    # Each fixed child starts outside preparation, without a cached owner.
    v.io._headscale_owner = None
    if case.startswith('refresh-'):
        v.io._headscale_preparing = False
    assert v.io._headscale_preparing is False
    before, calls = staged_inventory(v.fixture), list(v.calls)
    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail('address status entered mutation admission or token input')
    monkeypatch.setattr(v.lifecycle, 'capture', forbidden)
    monkeypatch.setattr(v.io, '_input', forbidden)
    def child(command: Any, **options: Any) -> Any:
        assert command == helper_generation.LIFECYCLE_COMMAND
        request = json.loads(options['input'])
        assert request['method'] == 'Enable' and request['step'] == 'address'
        assert request['expected'] is None and request['uid'] == os.getuid()
        result = v.lifecycle.dispatch(**request)
        return SimpleNamespace(returncode=0, stdout=json.dumps(result).encode())
    monkeypatch.setattr(helper_generation.subprocess, 'run', child)
    started = time.monotonic()
    with ExitStack() as held, monkeypatch.context() as readonly:
        if 'maximum' in case:
            for relative in ('/var/lib/happyranch-remote-access', '/var/lib/happyranch-remote-access/home-ca'):
                descriptor = os.open(v.path(relative), os.O_RDONLY | os.O_DIRECTORY)
                held.callback(os.close, descriptor)
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        readonly.setattr(fcntl, 'flock', forbidden)
        for name in ('fsync', 'unlink', 'replace', 'rename'): readonly.setattr(os, name, forbidden)
        assert helper_generation.HomeLifecycleClient('Enable', os.getuid()).address_status(.35) == expected
    elapsed = time.monotonic() - started
    assert elapsed < .35, f'address read exceeded child allowance: {elapsed}'
    if 'maximum' in case: print(f'C04 maximum-shaped {case}: {elapsed:.6f}s / .35s')
    assert staged_inventory(v.fixture) == before and v.calls == calls
    assert v.io._headscale_preparing is False and v.io._headscale_owner is None


def _settled_address_readonly(v: Any, expected: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The backend-only cut venue supplies its absent outer-holder receipt."""
    from runtime.remote_access import home_address_refresh as refresh
    holder = refresh._holder_record(v.io)
    refresh._write_holder(v.io, dict(format='home-refresh-custody@1', owner='1' * 32,
        state='settled', record=refresh._holder_digest(v.io)), expected=holder)
    before, calls = staged_inventory(v.fixture), list(v.calls)
    def forbidden(*args: Any, **kw: Any) -> None:
        pytest.fail('retained status mutated or acquired a lock')
    with monkeypatch.context() as readonly:
        readonly.setattr(fcntl, 'flock', forbidden)
        for name in ('fsync', 'replace', 'unlink'): readonly.setattr(os, name, forbidden)
        assert v.lifecycle.address_status(os.getuid()) == {'address': expected}
    assert staged_inventory(v.fixture) == before and v.calls == calls


def test_clean_enable_capture_without_headscale_account(composition: Any) -> None:
    v = composition
    assert v.io._headscale_shape() is None
    native = v.io._run
    scans = []

    def run(args: list[str], **kwargs: Any) -> tuple[int, str]:
        if args == ['ps', '-eo', 'ruid=,euid=,suid=,fuid=']:
            scans.append(args)
            return 0, '1001 1001 1001 1001\n'
        return native(args, **kwargs)

    v.io._run = run
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert json.loads(expected)['prestate'] == 'clean'
    assert scans and not v.head.present
    assert not v.calls and not v.account_creations


@pytest.mark.parametrize('journal_fails', [False, True])
def test_enable_effect_failure_journals_only_type_source_step(
        composition: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any,
        journal_fails: bool) -> None:
    import syslog
    from unittest.mock import Mock
    from runtime.remote_access import installer

    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    native = v.io._run
    secret = 'token=synthetic-secret https://private.invalid/auth /home/private-user pairing=12345'

    def run(argv: list[str], **kwargs: Any) -> tuple[int, str]:
        if Path(argv[0]).name == 'useradd':
            raise OSError(secret)
        return native(argv, **kwargs)

    v.io._run = run
    monkeypatch.setattr(h, 'ManagedInstaller', lambda **kwargs: v.io)
    monkeypatch.setattr(sys, 'argv', ['home_activation_backend.py'])
    info = v.path('/var/lib/happyranch-remote-access').stat()
    request = dict(method='Enable', uid=os.getuid(), step='enable',
                   expected=json.dumps([info.st_dev, info.st_ino, 0, expected]),
                   deadline=time.monotonic() + 30)
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode())))
    sent = Mock(side_effect=OSError('synthetic-journal-secret') if journal_fails else None)
    monkeypatch.setattr(syslog, 'syslog', sent)
    assert h.helper_main() == 1
    # The innermost real product frame calls the synthetic failing native runner.
    lines, start = inspect.getsourcelines(installer.ManagedInstaller._account)
    line = start + next(i for i, text in enumerate(lines) if 'code, _ = self._run(' in text)
    sent.assert_called_once_with(syslog.LOG_WARNING,
        'remote-access-activation-failure exception=OSError '
        f'source=runtime/remote_access/installer.py:{line} step=enable stage=account')
    emitted = str(sent.call_args)
    assert all(value not in emitted for value in (secret, 'synthetic-secret', 'private-user',
                                                  'https://', '12345', 'synthetic-journal-secret'))
    # The only child output is the closed generic category, even if journaling fails.
    assert capsys.readouterr() == ('{"preparationFailure":"activation-unverified"}\n', '')
    assert v.receipts.current() is None and not v.calls


@pytest.mark.parametrize('prestate', ['clean', 'staged-inert', 'prepared'])
def test_composed_enable_real_owners(composition: Any, monkeypatch: pytest.MonkeyPatch, prestate: str) -> None:
    v = composition
    assert not v.fixture.inputs.exists() and not v.fixture.key.exists()
    if prestate != 'clean': v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    if prestate == 'prepared':
        v.io.prepare_headscale()
        v.io.publish_home_units()
        v.io.publish_invite_config()
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert json.loads(expected)['prestate'] == prestate
    v.writes = home_unit_writes(monkeypatch, v.root)
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480) == {
        'outcome': 'ready', 'residue': []}
    ready = v.receipts.read(expected_generation=0)
    assert ready.phase == 'ready' and ready.local_node_stable_id == 'self-stable'
    assert len(v.mints) == 1 and not v.path('/etc/happyranch/enrollment.key').exists()
    assert len(v.account_creations) == 1
    assert json.loads(v.path('/etc/happyranch/sidecar.json').read_bytes())['home_binding']['activation_generation'] == 0
    calls, files = list(v.calls), staged_inventory(v.fixture)
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480)['outcome'] == 'ready'
    assert v.calls == calls and staged_inventory(v.fixture) == files and len(v.mints) == 1


@pytest.mark.parametrize('case', ['twice', 'failed-revoke'])
def test_composed_disable_reenable(composition: Any, case: str) -> None:
    v = composition
    for cycle in range(3 if case == 'twice' else 1):
        expected = v.lifecycle.capture('Enable', os.getuid())
        assert json.loads(expected)['prestate'] == ('clean' if cycle == 0 else 'post-disable')
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                    deadline=time.monotonic() + 480)['outcome'] == 'ready'
        ready = v.receipts.read(expected_generation=0)
        health = v.path('/run/happyranch-tsnet-sidecar/health.json')
        assert health.is_file() and health.stat().st_mode & 0o7777 == 0o644
        assert ready.ca_der_sha256 == hashlib.sha256(ssl.PEM_cert_to_DER_cert(v.head.ca_pem.decode())).hexdigest()
        assert len(v.mints) == cycle + 1 and len(set(v.mints)) == cycle + 1
        v.observers.close()
        v.observers = ExitStack()
        expected = v.lifecycle.capture('Disable', os.getuid())
        assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
        if case == 'failed-revoke':
            with pytest.raises(adapters.headscale_service.HeadscaleServiceError):
                v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected, revoke_succeeded=False)
            before, calls = staged_inventory(v.fixture), list(v.calls)
            # Existing failed cleanup authority is retained. A new Enable may
            # neither resume staging nor mutate this ready-but-stopped install.
            with pytest.raises((ActivationRefused, OSError, adapters.headscale_service.HeadscaleServiceError)):
                v.lifecycle.capture('Enable', os.getuid())
            assert staged_inventory(v.fixture) == before and v.calls == calls
            return
        assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected,
                                    revoke_succeeded=True) == {'outcome': 'off', 'residue': []}
        assert v.receipts.current() is None and v.transactions.read_optional() is None
        assert not v.path('/var/lib/happyranch-headscale/db.sqlite').exists()
        assert not v.path('/etc/happyranch/invite-issuer.json').exists()
        assert not health.parent.exists()
        v.admin.users, v.admin.nodes = (), ()
        v.head.ca_pem = ssl.DER_cert_to_PEM_cert(f'synthetic fresh public CA {cycle}'.encode()).encode()


@pytest.mark.parametrize('boundary', ['provision', 'prepare_headscale', 'publish_home_units',
                                      'publish_invite_config', 'enable'])
def test_composed_interruption_retry(composition: Any, monkeypatch: pytest.MonkeyPatch, boundary: str) -> None:
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    owner = h.HomeActivationBackend if boundary == 'enable' else v.io
    original = getattr(owner, boundary)
    def crash(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        raise Crash()
    with monkeypatch.context() as patch:
        patch.setattr(owner, boundary, crash)
        with pytest.raises(Crash):
            v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480)
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    assert v.receipts.read(expected_generation=0).phase == 'ready' and len(v.mints) == 1


@pytest.mark.parametrize('boundary', ['binding', 'provision', 'prepare_headscale', 'publish_home_units',
                                      'publish_invite_config', 'enable'])
def test_composed_original_deadline(composition: Any, monkeypatch: pytest.MonkeyPatch, boundary: str) -> None:
    v = composition
    now = [100.0]
    monkeypatch.setattr(h.time, 'monotonic', lambda: now[0])
    expected = v.lifecycle.capture('Enable', os.getuid())
    owner = h if boundary == 'binding' else h.HomeActivationBackend if boundary == 'enable' else v.io
    method = 'bootstrap_owner' if boundary == 'binding' else boundary
    original = getattr(owner, method)
    at_expiry = []
    def expire(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        now[0] = 580.0
        at_expiry.append((staged_inventory(v.fixture), list(v.calls), list(v.mints)))
        return result
    with monkeypatch.context() as patch:
        patch.setattr(owner, method, expire)
        with pytest.raises(ActivationRefused):
            v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=580.0)
    assert not v.mints or boundary == 'enable'
    assert at_expiry == [(staged_inventory(v.fixture), v.calls, v.mints)]


@pytest.mark.parametrize('case', ['partial', 'failed', 'pending', 'uid', 'unsafe', 'unknown', 'txn', 'source', 'audit', 'headscale-mode', 'clean-ca', 'clean-unit'])
def test_composed_capture_refusal(composition: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = composition
    corrupt_composition(v, case)
    before, calls = staged_inventory(v.fixture), list(v.calls)
    writes = home_unit_writes(monkeypatch, v.root)
    from runtime.remote_access.installer import InstallerError
    with pytest.raises((ValueError, OSError, TypeError, InstallerError)):
        v.lifecycle.capture('Enable', os.getuid() + 1 if case == 'uid' else os.getuid())
    assert staged_inventory(v.fixture) == before and v.calls == calls and writes == []
    assert v.receipts.current() is None and not v.mints


def corrupt_composition(v: Any, case: str) -> None:
    """Same fixed refusal inputs for owner and pre-auth transport boundaries."""
    if case == 'clean-ca':
        put(v.path('/var/lib/happyranch-remote-access/home-ca/ca.key'), b'synthetic unreceipted CA private key')
        put(v.path('/var/lib/happyranch-remote-access/home-ca/ca.pem'), v.head.ca_pem)
        v.path('/var/lib/happyranch-remote-access/home-ca').chmod(0o700)
        return
    if case == 'clean-unit':
        put(v.path(MEMBER_PATHS[0]), render_headscale_unit().encode(), 0o644)
        v.path('/etc/systemd').chmod(0o755)
        v.path('/etc/systemd/system').chmod(0o755)
        return
    v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    if case == 'partial': v.path('/etc/happyranch/provision.json').unlink()
    if case == 'failed':
        v.io.publish_home_units()
        v.states[adapters._CONNECTOR] = 'failed'
    if case == 'pending': v.path('/etc/happyranch/.sidecar.json.pending').touch(mode=0o600)
    if case == 'unsafe': v.path('/etc/happyranch/sidecar.json').chmod(0o666)
    if case == 'unknown': v.path('/etc/happyranch/unknown').touch(mode=0o600)
    if case == 'txn': put(v.path(TRANSACTION_PATH), b'{}')
    if case == 'source': v.fixture.token.write_bytes(b'synthetic rotated token')
    if case == 'audit': put(v.path('/var/lib/happyranch-remote-access/home-audit.jsonl'), b'synthetic unsafe audit', 0o644)
    if case == 'headscale-mode':
        v.io.prepare_headscale()
        v.path('/etc/happyranch/headscale').chmod(0o755)


@pytest.mark.parametrize('when', ['before-lock', 'under-lock'])
def test_composed_capture_cas_drift(composition: Any, monkeypatch: pytest.MonkeyPatch, when: str) -> None:
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    original = h._OperationTransactions.locked
    @contextmanager
    def locked(store: Any) -> Iterator[int]:
        with original(store) as parent:
            v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
            yield parent
    if when == 'before-lock': v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    else: monkeypatch.setattr(h._OperationTransactions, 'locked', locked)
    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail('CAS drift reached a staging effect owner')
    monkeypatch.setattr(v.lifecycle, '_enable_staging', forbidden)
    with pytest.raises(ActivationRefused):
        v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480)
    assert v.receipts.current() is None and not v.calls and not v.mints


def test_composed_clean_helper_writes_stay_in_b8(composition: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = composition
    entries = [line.split('=', 1)[1] for line in Path(
        'packaging/linux/systemd/happyranch-remote-access-helper.service').read_text().splitlines()
        if line.startswith('ReadWritePaths=')]
    allowed = [Path(entry.lstrip('-/')) for entry in entries
               if not entry.startswith('-') or v.path(entry[1:]).is_dir()]
    before = staged_inventory(v.fixture)
    v.track_systemd_paths = True
    v.writes = home_unit_writes(monkeypatch, v.root)
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    after = staged_inventory(v.fixture)
    changed = {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}
    helper_changes = changed - v.systemd_paths
    assert v.writes and helper_changes and v.systemd_writes and v.systemd_paths
    outside = sorted({path for path in [*v.writes, *helper_changes]
                      if not any(Path(path).is_relative_to(root) for root in allowed)})
    assert not outside, outside


@pytest.mark.parametrize('failure', ['refusal', 'provision-drift', 'config-custody'])
def test_thr327_renewal_failure_starts_no_unit(
        composition: Any, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """A forward Enable policy-renewal refusal must precede every unit start."""
    v = composition
    v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert json.loads(expected)['prestate'] == 'staged-inert'
    attempts = []
    effect_calls = []
    publish = HomeActivationTransactionStore.publish
    def intent(store: Any, value: Any, **kwargs: Any) -> None:
        publish(store, value, **kwargs)
        if (value.phase == 'activating' and value.effects[-1].name == 'headscale_start_verify'
                and value.effects[-1].state == 'intent'):
            effect_calls.append(len(v.calls))
    monkeypatch.setattr(HomeActivationTransactionStore, 'publish', intent)
    renew = v.io._renew_policy_locked
    def refuse(*, fresh_auth: bool) -> None:
        assert_locked(v)
        assert fresh_auth is True
        attempts.append('renewal refused')
        if failure == 'refusal':
            raise adapters.installer.InstallerError('synthetic renewal refusal')
        renew(fresh_auth=fresh_auth)
        if failure == 'provision-drift':
            path = v.path('/etc/happyranch/provision.json')
            raw = json.loads(path.read_bytes())
            raw['digests']['release-daemon.json'] = 'a' * 64
            path.write_bytes(json.dumps(raw, sort_keys=True).encode())
        else:
            v.path('/etc/happyranch/connector.json').chmod(0o666)
    monkeypatch.setattr(v.io, '_renew_policy_locked', refuse)
    with pytest.raises(ActivationRefused):
        v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                             deadline=time.monotonic() + 480)
    assert attempts == ['renewal refused']  # The intended guard actually ran.
    started = [call for call in v.calls if call[0] in ('enable', 'start')]
    assert not started, started
    assert len(effect_calls) == 1 and v.calls[effect_calls[0]:] == []


def test_thr327_noop_renewal_still_requires_current(composition: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.test_installer_token_custody import expire_staged_policy
    v = composition
    v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    expire_staged_policy(v.fixture, monkeypatch)
    attempts = []
    def noop(*, fresh_auth: bool) -> None:
        assert_locked(v)
        assert fresh_auth is True
        attempts.append('no publication')
    monkeypatch.setattr(v.io, '_renew_policy_locked', noop)
    expected = v.lifecycle.capture('Enable', os.getuid())
    with pytest.raises(ActivationRefused):
        v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480)
    assert attempts == ['no publication']
    assert not [call for call in v.calls if call[0] in ('enable', 'start')]


@pytest.mark.parametrize('receipt_exists', [False, True])
@pytest.mark.parametrize('renewal', ['fresh', 'noop', 'refused'])
def test_prepared_retry_restages_expired_policy_before_preflight(
        composition: Any, monkeypatch: pytest.MonkeyPatch, receipt_exists: bool, renewal: str) -> None:
    from scripts.test_installer_token_custody import expire_staged_policy
    v = composition
    v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    v.io.prepare_headscale()
    v.io.publish_home_units()
    v.io.publish_invite_config()
    if receipt_exists:
        h.HomeActivationPrepare(io=v.io).prepare(expected_generation=0, authenticated=True)
    expire_staged_policy(v.fixture, monkeypatch)
    before = json.loads(v.path('/etc/happyranch/policy.json').read_bytes())
    renew = v.io._renew_policy_locked
    calls = []
    def restage(*, fresh_auth: bool) -> None:
        assert_locked(v)
        calls.append(v.transactions.read_optional())
        if renewal == 'refused':
            raise adapters.installer.InstallerError('synthetic renewal refusal')
        if renewal == 'fresh':
            renew(fresh_auth=fresh_auth)
    monkeypatch.setattr(v.io, '_renew_policy_locked', restage)
    expected = v.lifecycle.capture('Enable', os.getuid())
    if renewal == 'fresh':
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                    deadline=time.monotonic() + 480)['outcome'] == 'ready'
        policy = json.loads(v.path('/etc/happyranch/policy.json').read_bytes())
        assert policy['revision'] > before['revision'] and policy['issued_at'] > before['issued_at']
        assert len(v.mints) == 1
    else:
        with pytest.raises(ActivationRefused):
            v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                 deadline=time.monotonic() + 480)
        assert not v.mints and not [call for call in v.calls if call[0] in ('enable', 'start')]
    assert calls and calls[0] is None  # Fresh envelope precedes activation preflight intent.


def test_thr327_stale_health_cannot_make_enable_ready(composition: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = composition
    v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    runtime = v.path('/run/happyranch-tsnet-sidecar')
    runtime.mkdir(mode=0o755)
    stale = b'{"backend":"Running","ready":true}'
    put(runtime / 'health.json', stale, 0o644)
    # Simulate native services starting without their live observation listener.
    monkeypatch.setattr(v.observers, 'enter_context', lambda context: None)
    start = v.io.manager.start
    def no_peer(name: str, **kwargs: Any) -> None:
        start(name, **kwargs)
        if name == adapters._TARGET:
            put(runtime / 'health.json', stale, 0o644)
    monkeypatch.setattr(v.io.manager, 'start', no_peer)
    expected = v.lifecycle.capture('Enable', os.getuid())
    with pytest.raises(ActivationRefused):
        v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480)
    assert ['start', adapters._TARGET] in v.calls
    assert v.states[adapters._SIDECAR] == 'active' and v.admin.key.used
    assert not (runtime / 'observe.sock').exists() and (runtime / 'health.json').read_bytes() == stale
    assert v.receipts.current().phase == 'failed_uncertain'
    assert v.transactions.read_optional().effects[-1].name == 'managed_services'


@pytest.mark.parametrize('expired', [False, True])
@pytest.mark.parametrize('entry', ['recover', 'enable'])
def test_thr327_old_headscale_intent_never_renews(
        venue: Venue, monkeypatch: pytest.MonkeyPatch, expired: bool, entry: str) -> None:
    from runtime.remote_access.home_activation_txn import HomeActivationTransaction
    from scripts.test_installer_token_custody import expire_staged_policy
    v = venue
    v.backend._prepare.prepare(expected_generation=7, authenticated=True)
    receipt = v.receipts.read(expected_generation=7)
    # Literal old-format wire keys and prefix, independent of the current writer.
    raw = {key: getattr(receipt, key) for key in (
        'release_uid', 'home_id', 'control_plane_id', 'connector_id', 'activation_generation',
        'operation_id', 'ca_der_sha256', 'dial_ip')}
    raw.update(format='home-activation-txn@1', phase='activating', effects=[
        dict(name='preflight', state='done', member_digests={}),
        dict(name='headscale_start_verify', state='intent', member_digests={})])
    data = json.dumps(raw, sort_keys=True).encode()
    parsed = HomeActivationTransaction.parse(data)
    # This writer module is byte-identical to the pre-fix main writer.
    data = parsed.to_bytes()
    assert json.loads(data) == raw
    put(v.path(TRANSACTION_PATH), data)
    put(v.path(ACTIVATION_PATH), replace(receipt, phase='activating').to_bytes())
    if expired:
        expire_staged_policy(SimpleNamespace(root=v.root), monkeypatch)
    active = v.receipts.current()
    coordinator, _, _ = v.backend._compose(active)
    assert coordinator._owner.verify('preflight', active) is (not expired)
    calls = []
    def forbidden(*args: Any, **kwargs: Any) -> None:
        calls.append('renew')
        pytest.fail('old journal recovery must never renew')
    monkeypatch.setattr(v.receipts._io, '_renew_policy_locked', forbidden)
    before = unit_config_bytes(v), list(v.audit), list(v.native.calls)
    # Existing I3a semantics: an interrupted nonterminal prefix is terminalized,
    # never resumed, including an intent predating early renewal.
    with pytest.raises(ActivationRefused):
        if entry == 'recover':
            v.backend.recover(expected_generation=7, expected_operation_id=receipt.operation_id,
                              fresh_authenticated=True)
        else:
            v.backend.enable(expected_generation=7, authenticated=True)
    terminal = v.transactions.read_optional()
    assert terminal.phase == 'failed_uncertain' and terminal.effects == parsed.effects
    assert v.receipts.current().phase == 'failed_uncertain' and calls == []
    assert (unit_config_bytes(v), v.audit, v.native.calls) == before


@pytest.mark.parametrize('case,eligible', [
    ('clean', False), ('staged-inert', False), ('failed', True), ('partial', True),
    ('receipt', False), ('missing-generation', False),
])
def test_replacement_status_readonly(composition: Any, monkeypatch: pytest.MonkeyPatch,
                                     case: str, eligible: bool) -> None:
    from runtime.remote_access import helper_generation
    v = composition
    if case == 'receipt':
        expected = v.lifecycle.capture('Enable', os.getuid())
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
            deadline=time.monotonic() + 480)['outcome'] == 'ready'
    elif case != 'clean':
        corrupt_composition(v, 'failed' if case == 'missing-generation' else case)
    if case == 'missing-generation':
        candidate = v.io.replacement_inventory()
        monkeypatch.setattr(v.io, 'replacement_inventory', lambda: replace(candidate,
            journal_generation=None, inventory_generation=None))
    before, calls = staged_inventory(v.fixture), list(v.calls)
    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail('status entered a mutating capture or release-token input')
    monkeypatch.setattr(v.lifecycle, 'capture', forbidden)
    monkeypatch.setattr(v.io, '_input', forbidden)
    if case == 'receipt':
        monkeypatch.setattr(v.io, 'replacement_inventory', forbidden)
    # Exercise the actual fixed client request shape and backend dispatch. Only
    # subprocess transport is isolated; the installer/receipt readers are real.
    def child(command: Any, **options: Any) -> Any:
        assert command == helper_generation.LIFECYCLE_COMMAND
        request = json.loads(options['input'])
        assert request['method'] == 'ReplaceFailed' and request['step'] == 'status'
        assert request['expected'] is None and request['uid'] == os.getuid()
        result = v.lifecycle.dispatch(**request)
        return SimpleNamespace(returncode=0, stdout=json.dumps(result).encode())
    monkeypatch.setattr(helper_generation.subprocess, 'run', child)
    assert helper_generation.HomeLifecycleClient('ReplaceFailed', os.getuid()).replacement_status(2) is eligible
    assert staged_inventory(v.fixture) == before and v.calls == calls


def test_composed_replace_failed_then_enable(composition: Any) -> None:
    v = composition
    v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    v.io.publish_home_units()
    v.states[adapters._CONNECTOR] = 'failed'
    assert v.io.inventory().state == 'known-failed-or-partial'
    from runtime.remote_access.home_activation import HomeActivationError
    phases = []
    # Existing B17 deliberately advances one bounded phase per fresh-auth call;
    # its exact source/config/unit/staging/closure owner is unchanged here.
    for _ in range(8):
        assert v.lifecycle.replacement_status() == {'can_replace_failed': True}
        expected = v.lifecycle.capture('ReplaceFailed', os.getuid())
        try:
            result = v.lifecycle.dispatch('ReplaceFailed', os.getuid(), 'replace', expected)
        except HomeActivationError:
            candidate = v.io.replacement_inventory()
            assert candidate.installation.state == 'known-failed-or-partial' and candidate.journal_generation
            phase = candidate.installation.detail
            assert phase not in phases
            phases.append(phase)
        else:
            assert result == {'outcome': 'off', 'residue': []}
            assert v.lifecycle.replacement_status() == {'can_replace_failed': False}
            break
    else:
        pytest.fail('existing replacement closure did not finish within its documented phases')
    assert v.io.inventory().detail == 'staged-inert'
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    assert v.receipts.read(expected_generation=0).phase == 'ready'


def post_disable_interrupted(v: Any, monkeypatch: pytest.MonkeyPatch, boundary: str, *,
                             rollovers: int = 1, retained_generation: int = 0) -> Any:
    """Real PD -> interruption -> B7, including a newly materialized CA."""
    from datetime import timedelta
    from runtime.remote_access.home_live_config import HomeLiveConfigOwner
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    old_ca = v.receipts.current().ca_der_sha256
    v.observers.close()
    v.observers = ExitStack()
    expected = v.lifecycle.capture('Disable', os.getuid())
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected, revoke_succeeded=True)['outcome'] == 'off'
    v.admin.users, v.admin.nodes = (), ()
    if retained_generation:
        # Synthetic old-generation variation of the exact deterministic tail.
        path = v.path('/etc/happyranch/sidecar.json')
        data = path.read_bytes()
        assert data.count(b'"activation_generation":0') == 1
        path.write_bytes(data.replace(b'"activation_generation":0',
                                     f'"activation_generation":{retained_generation}'.encode()))
    v.head.ca_pem = ssl.DER_cert_to_PEM_cert(b'synthetic replacement CA').encode()
    for generation in range(rollovers):
        expected = v.lifecycle.capture('Enable', os.getuid())
        connector_inode = v.path('/etc/happyranch/connector.json').stat().st_ino
        retained_sidecar = v.path('/etc/happyranch/sidecar.json').read_bytes()
        with monkeypatch.context() as patch:
            if boundary == 'publish_invite_config':
                publish = v.io.publish_invite_config
                def interrupted(**kw: Any) -> None:
                    publish(**kw)
                    raise Crash()
                patch.setattr(v.io, 'publish_invite_config', interrupted)
            elif boundary == 'home_config-partial':
                publish = HomeLiveConfigOwner._publish
                def interrupted(owner: Any, name: str, *args: Any) -> None:
                    publish(owner, name, *args)
                    if name == 'connector.json': raise Crash()
                patch.setattr(HomeLiveConfigOwner, '_publish', interrupted)
            else:
                publish = h.HomeActivationCoordinator._publish_transaction
                def interrupted(owner: Any, txn: Any, *args: Any) -> None:
                    publish(owner, txn, *args)
                    effect = txn.effects[-1]
                    name = 'home_config' if boundary == 'home_config-intent' else boundary
                    state = 'intent' if boundary == 'home_config-intent' else 'done'
                    if effect.name == name and effect.state == state: raise Crash()
                patch.setattr(h.HomeActivationCoordinator, '_publish_transaction', interrupted)
            with pytest.raises(Crash):
                v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480)
        if boundary == 'publish_invite_config':
            break
        assert v.receipts.current().ca_der_sha256 != old_ca
        if boundary == 'credential_staging':
            assert all(e.name != 'home_config' for e in v.transactions.read_optional().effects)
            retained = json.loads(v.path('/etc/happyranch/sidecar.json').read_bytes())
            assert retained['control_tls']['ca_sha256'] == old_ca
            assert retained['home_binding']['activation_generation'] == retained_generation
        if boundary.startswith('home_config-'):
            assert v.transactions.read_optional().effects[-1] == Effect('home_config', 'intent', {})
            assert v.path('/etc/happyranch/sidecar.json').read_bytes() == retained_sidecar
            assert (v.path('/etc/happyranch/connector.json').stat().st_ino != connector_inode) == (
                boundary == 'home_config-partial')
        # Unchanged Ruling 17 first marks the interrupted current pair terminal.
        with pytest.raises(ActivationRefused):
            v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                 deadline=time.monotonic() + 480)
        assert v.receipts.current().phase == 'failed_uncertain'
        # Native key expiry and no node are the existing B7 rollover proof.
        v.admin.key = replace(v.admin.key, expiration=datetime.now(timezone.utc) - timedelta(seconds=1))
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                    deadline=time.monotonic() + 480)['outcome'] == 'prepared'
        assert v.receipts.current().activation_generation == generation + 1
    return v.receipts.current()


@pytest.mark.parametrize('boundary,rollovers,retained_generation', [
    ('publish_invite_config', 1, 0), ('home_config', 1, 0),
    ('credential_staging', 1, 0), ('credential_staging', 2, 0),
    ('credential_staging', 1, 1), ('credential_staging', 1, 7),
])
def test_composed_post_disable_interruption(composition: Any, monkeypatch: pytest.MonkeyPatch,
        boundary: str, rollovers: int, retained_generation: int) -> None:
    v = composition
    prepared = post_disable_interrupted(v, monkeypatch, boundary,
        rollovers=rollovers, retained_generation=retained_generation)
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    ready = v.receipts.current()
    assert ready.activation_generation == (0 if boundary == 'publish_invite_config' else rollovers)
    assert ready.phase == 'ready'
    if prepared is not None:
        assert ready.ca_der_sha256 == prepared.ca_der_sha256
    sidecar = json.loads(v.path('/etc/happyranch/sidecar.json').read_bytes())
    assert sidecar['home_binding']['activation_generation'] == ready.activation_generation
    assert sidecar['control_tls']['ca_sha256'] == ready.ca_der_sha256
    assert v.transactions.read_optional().matches(ready)


@pytest.mark.parametrize('case', ['home_config-intent', 'home_config-partial', 'two-additions',
    'foreign-tail', 'stable-ID', 'connector-drift', 'strip-mismatch', 'pending'])
def test_composed_post_disable_rollover_refuses_without_effects(
        composition: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    from runtime.remote_access.home_live_config import HomeLiveConfigOwner, _addition
    v = composition
    prepared = post_disable_interrupted(v, monkeypatch,
        case if case.startswith('home_config-') else 'credential_staging')
    path = v.path('/etc/happyranch/sidecar.json')
    data = path.read_bytes()
    if case == 'two-additions':
        end = data.rindex(b'}')
        path.write_bytes(data[:end] + _addition(prepared) + data[end:])
    if case == 'foreign-tail':
        end = data.rindex(b'}')
        path.write_bytes(data[:end] + b',"foreign":true' + data[end:])
    if case == 'stable-ID':
        needle = b'"home_id":"' + prepared.home_id.encode() + b'"'
        assert data.count(needle) == 1
        path.write_bytes(data.replace(needle, b'"home_id":"foreign-home"'))
    if case == 'connector-drift':
        connector = v.path('/etc/happyranch/connector.json')
        connector.write_bytes(connector.read_bytes() + b' ')
    if case == 'strip-mismatch': path.write_bytes(b' ' + data)
    if case == 'pending': put(path.with_name('.sidecar.json.pending'), b'synthetic pending')
    before = staged_inventory(v.fixture)
    calls, mints = len(v.calls), len(v.mints)
    writes = home_unit_writes(monkeypatch, v.root)
    config = HomeLiveConfigOwner(io=v.io, expected_generation=prepared.activation_generation,
        expected_operation_id=prepared.operation_id)
    assert not config.verify('preflight', prepared), case
    assert writes == [] and staged_inventory(v.fixture) == before
    assert v.calls[calls:] == [] and len(v.mints) == mints


@pytest.fixture
def venue(live_venue: Venue, monkeypatch: pytest.MonkeyPatch) -> Venue:
    v = live_venue
    monkeypatch.setattr(h.os, "geteuid", lambda: 0)
    v.path(ACTIVATION_PATH).unlink()
    v.path(MEMBER_PATHS[0]).write_bytes(render_headscale_unit().encode())
    v.legacy = managed_units("source")[adapters._SIDECAR].encode()
    v.home = v.legacy.replace(b"NotifyAccess=main", b"Environment=SSL_CERT_FILE=/etc/happyranch/control-ca.pem\nEnvironment=SSL_CERT_DIR=/etc/happyranch/empty-ca-directory\nNotifyAccess=main", 1)
    v.path(SIDECAR).write_bytes(v.legacy)
    v.path("/etc/happyranch/headscale").chmod(0o700)
    # The mocked publication above claims this exact installed member exists.
    v.path("/etc/happyranch/empty-ca-directory").mkdir(mode=0o755)
    v.path("/run").mkdir(mode=0o755)
    v.active = False
    v.fail = None
    v.audit = []
    base_run = v.native.run

    def run(args: list[str], **kwargs: Any) -> tuple[int, str]:
        if args[0] == "ps":
            return 0, "99999 99999 99999 99999\n"
        if args[1] == "show":
            name = args[2]
            if name == adapters._HEADSCALE and not v.active:
                v.native.override.update(ActiveState="inactive", SubState="dead", MainPID="0")
            else:
                v.native.override.update(ActiveState="active", SubState=("waiting" if name == "happyranch-remote-access-policy-renew.timer" else "running"), MainPID=str(os.getpid()))
            v.native.override.update(ControlPID="0", ControlGroup="", Job="")
            if name == "happyranch-remote-access-policy-renew.timer":
                v.native.override["UnitFileState"] = "enabled"
        else:
            txn = v.transactions.read_optional()
            receipt_path = v.path(ACTIVATION_PATH)
            phase = v.receipts.current().phase if receipt_path.exists() else None
            v.audit.append((args[1:], phase, txn.effects[-1] if txn else None, v.path(SIDECAR).read_bytes()))
            # Independent descriptor must be excluded even between coordinator
            # contexts, including Prepare's reload and publish_ready's observer.
            assert_locked(v)
            if args[1] == "enable" and args[2] == adapters._HEADSCALE:
                link = v.path(OWNED_LINK)
                link.parent.mkdir(mode=0o755, exist_ok=True)
                if link.is_symlink():
                    assert os.readlink(link) == OWNED_LINK_TARGET
                else:
                    link.symlink_to(OWNED_LINK_TARGET)
            if args[1] == "enable" and args[2] == 'happyranch-remote-access-policy-renew.timer':
                link = v.path('/etc/systemd/system/happyranch-managed.target.wants/' + args[2])
                link.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                if not link.is_symlink():
                    link.symlink_to('/usr/lib/systemd/system/' + args[2])
            if args[1] == "start" and args[2] == adapters._HEADSCALE:
                v.active = True
            if args[1:] == ["start", adapters._TARGET]:
                consumed(v)
            if args[1] == v.fail and phase == "activating":
                raise OSError("synthetic lost native reply")
        return base_run(args, **kwargs)

    io = v.receipts._io
    io.manager = SystemdServiceManager(system=True, run=run)
    io._run = run
    v.admin.nodes = (HeadscaleNode(1, HeadscaleUser(1, "happyranch-node"), "c" * 64, ("100.64.0.10",)),)
    v.admin.list_nodes = lambda **kw: v.admin.nodes
    monkeypatch.setattr(adapters.home_admin, "RootHeadscaleAdminOperations", lambda: v.admin)
    monkeypatch.setattr(adapters.VerifierClient, "resolve", lambda self: 12345)
    v.backend = h.HomeActivationBackend(io=io)
    return v


def assert_locked(v: Venue) -> None:
    fd = os.open(v.path("/var/lib/happyranch-remote-access"), os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(BlockingIOError):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(fd)


@contextmanager
def observations(v: Venue) -> Iterator[list[bytes]]:
    """Existing observe-self protocol, repeated for real owner verification reads."""
    path = v.path("/run/happyranch-tsnet-sidecar/observe.sock")
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(f"/proc/self/fd/{parent}/{path.name}")
    path.chmod(0o600)
    listener.listen(8)
    listener.settimeout(0.1)
    stop, requests, errors = threading.Event(), [], []
    def serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            with conn:
                try:
                    conn.settimeout(1)
                    request = b""
                    while chunk := conn.recv(128):
                        request += chunk
                    requests.append(request)
                    assert_locked(v)
                    receipt = v.receipts.current()
                    observed = v.loaded_observation() if hasattr(v, 'loaded_observation') else reply(receipt)
                    conn.sendall(json.dumps(observed).encode())
                except BaseException as error:
                    errors.append(error)
    thread = getattr(v, 'thread_factory', threading.Thread)(target=serve)
    thread.start()
    try:
        yield requests
    finally:
        stop.set()
        thread.join(2)
        listener.close()
        path.unlink()
        os.close(parent)
        assert not thread.is_alive() and not errors


def gate(v: Venue) -> HomeUnitGate:
    return HomeUnitGate(root=v.root, root_owner=v.owner_ids,
        expected_release_uid=v.prepared.release_uid, expected_home_id="home",
        expected_control_plane_id="control", expected_connector_id="connector", expected_generation=7)


def test_prepare_order_and_exact_home_retry(venue: Venue) -> None:
    v = venue
    # Simulate the allowed residual from a crash after rename, before receipt.
    v.path(MEMBER_PATHS[0]).write_bytes(render_headscale_unit(home_transport=True).encode())
    with pytest.raises(HomeUnitGateError):
        gate(v).inspect()
    before = v.path(SIDECAR).read_bytes()
    generation, operation = v.backend._prepare.prepare(expected_generation=7, authenticated=True)
    receipt = v.receipts.read(expected_generation=7)
    assert (generation, operation) == (7, receipt.operation_id)
    assert receipt.phase == "prepared" and len(operation) == 32 and set(operation) <= set("0123456789abcdef")
    assert dict(receipt.member_digests) == {p: hashlib.sha256(v.path(p).read_bytes()).hexdigest() for p in MEMBER_PATHS}
    assert v.path(SIDECAR).read_bytes() == before == v.legacy
    assert v.audit == [(["daemon-reload"], None, None, v.legacy)]
    assert not v.path(OWNED_LINK).exists() and v.transactions.read_optional() is None
    gate(v).inspect()


@pytest.mark.parametrize("case", ["receipt", "txn", "receipt-pending", "txn-pending", "unit-pending",
    "caller-G", "nonroot", "unauthenticated", "running", "link", "foreign-unit", "source",
    "member", "provision", "sidecar-unit"])
def test_prepare_admission(venue: Venue, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = venue
    if case == "caller-G":
        generation, operation = v.backend._prepare.prepare(expected_generation=8, authenticated=True)
        prepared = v.receipts.read(expected_generation=8)
        assert (generation, operation) == (8, prepared.operation_id)
        assert prepared.phase == 'prepared' and v.transactions.read_optional() is None
        assert v.path(SIDECAR).read_bytes() == v.legacy
        assert v.audit == [(['daemon-reload'], None, None, v.legacy)]
        return
    if case == "receipt": v.path(ACTIVATION_PATH).write_bytes(v.prepared.to_bytes())
    if case == "txn": v.path(TRANSACTION_PATH).write_bytes(b"{}")
    if case.endswith("pending"):
        path = {"receipt-pending": ACTIVATION_PATH, "txn-pending": TRANSACTION_PATH,
                "unit-pending": MEMBER_PATHS[0]}[case]
        v.path(path).with_name("." + Path(path).name + ".pending").write_bytes(b"uncertain")
    if case == "nonroot": monkeypatch.setattr(h.os, "geteuid", lambda: 1000)
    if case == "running": v.active = True
    if case == "link":
        link = v.path(OWNED_LINK)
        link.parent.mkdir(mode=0o755)
        link.symlink_to(OWNED_LINK_TARGET)
    if case == "foreign-unit": v.path(MEMBER_PATHS[0]).write_bytes(b"foreign")
    if case == "source": v.source.write_bytes(b"synthetic rotation")
    if case == "member": v.path("/etc/happyranch/headscale/policy.hujson").write_bytes(b"foreign")
    if case == "provision": v.path("/etc/happyranch/provision.json").write_bytes(b"{}")
    if case == "sidecar-unit": v.path(SIDECAR).write_bytes(b"foreign")
    before = {p: v.path(p).read_bytes() for p in (MEMBER_PATHS[0], SIDECAR)}
    if case == "sidecar-unit":
        # Prepare NEVER publishes or selects a sidecar; E1a refuses it before intent.
        v.backend._prepare.prepare(expected_generation=7, authenticated=True)
        prepared = v.receipts.read(expected_generation=7)
        coordinator, _, _ = v.backend._compose(prepared)
        with pytest.raises(ActivationRefused): coordinator.run(prepared)
        assert v.transactions.read_optional() is None
    else:
        with pytest.raises(ActivationRefused):
            v.backend._prepare.prepare(expected_generation=7,
                                       authenticated=case != "unauthenticated")
        if case not in ("member", "provision"):
            assert v.path(MEMBER_PATHS[0]).read_bytes() == before[MEMBER_PATHS[0]]
        else:
            # Validation after the only permitted unit mutation leaves drift.
            assert not v.path(ACTIVATION_PATH).exists()
            with pytest.raises(HomeUnitGateError): gate(v).inspect()
    assert v.path(SIDECAR).read_bytes() == before[SIDECAR]
    assert all(call[0] == ["daemon-reload"] for call in v.audit)


def test_prepare_rotation_before_rename_retains_pending(venue: Venue, monkeypatch: pytest.MonkeyPatch) -> None:
    v = venue
    original = os.fsync
    def rotate(descriptor: int) -> None:
        pending = v.path(MEMBER_PATHS[0]).with_name(".happyranch-headscale.service.pending")
        if pending.exists(): v.source.write_bytes(b"synthetic rotated source")
        original(descriptor)
    monkeypatch.setattr(os, "fsync", rotate)
    with pytest.raises(ActivationRefused):
        v.backend._prepare.prepare(expected_generation=7, authenticated=True)
    assert v.path(MEMBER_PATHS[0]).read_bytes() == render_headscale_unit().encode()
    assert v.path(MEMBER_PATHS[0]).with_name(".happyranch-headscale.service.pending").read_bytes() == render_headscale_unit(home_transport=True).encode()
    assert not v.path(ACTIVATION_PATH).exists() and not v.audit


def test_prepare_crash_residual(venue: Venue, monkeypatch: pytest.MonkeyPatch) -> None:
    v = venue
    def crash() -> None: raise OSError("synthetic reload loss")
    monkeypatch.setattr(v.receipts._io.manager, "daemon_reload", crash)
    with pytest.raises(ActivationRefused):
        v.backend._prepare.prepare(expected_generation=7, authenticated=True)
    assert v.path(MEMBER_PATHS[0]).read_bytes() == render_headscale_unit(home_transport=True).encode()
    assert v.path(SIDECAR).read_bytes() == v.legacy
    assert not v.path(ACTIVATION_PATH).exists() and not v.path(TRANSACTION_PATH).exists()
    with pytest.raises(HomeUnitGateError): gate(v).inspect()


def test_backend_enable_and_recover_real_owners(venue: Venue) -> None:
    v = venue
    with observations(v) as requests:
        ready = v.backend.enable(expected_generation=7, authenticated=True)
        assert ready.phase == "ready" and ready.local_node_stable_id == "self-stable"
        assert ready.home_endpoint == "100.64.0.10:443"
        assert v.path(SIDECAR).read_bytes() == v.home
        txn = v.transactions.read_optional()
        assert txn.phase == "joined" and tuple(e.name for e in txn.effects) == EFFECTS
        assert all(e.state == "done" for e in txn.effects)
        assert len(requests) == 4
        # First reload is Prepare (no receipt, legacy sidecar); second is
        # Headscale intent; final reload must follow managed_services intent.
        reloads = [row for row in v.audit if row[0] == ["daemon-reload"]]
        assert reloads[0][1:3] == (None, None)
        assert reloads[-1][1:3] == ("activating", Effect("managed_services", "intent", {}))
        assert reloads[-1][3] == v.home
        assert [row[0] for row in v.audit] == [["daemon-reload"], ["daemon-reload"],
            ["enable", adapters._HEADSCALE], ["start", adapters._HEADSCALE], ["daemon-reload"],
            ["enable", "happyranch-remote-access-policy-renew.timer"],
            ["enable", "happyranch-release-verifier.socket"], ["enable", adapters._TARGET], ["start", adapters._TARGET]]
        v.path(ACTIVATION_PATH).write_bytes(replace(ready, phase="failed_uncertain").to_bytes())
        v.path(TRANSACTION_PATH).write_bytes(replace(txn, phase="failed_uncertain").to_bytes())
        before = list(v.audit)
        policy_before = v.path('/etc/happyranch/policy.json').read_bytes()
        recovered = v.backend.recover(expected_generation=7, expected_operation_id=ready.operation_id,
                                       fresh_authenticated=True)
        assert recovered == ready and v.audit == before and len(requests) == 7
        assert v.path('/etc/happyranch/policy.json').read_bytes() == policy_before


@pytest.mark.parametrize("case", ["enable-auth", "enable-root", "enable-G", "recover-auth", "recover-O", "recover-G", "recover-root"])
def test_backend_admission(venue: Venue, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = venue
    if case.startswith("recover"):
        with observations(v):
            ready = v.backend.enable(expected_generation=7, authenticated=True)
            txn = v.transactions.read_optional()
            put(v.path(ACTIVATION_PATH), replace(ready, phase="failed_uncertain").to_bytes())
            put(v.path(TRANSACTION_PATH), replace(txn, phase="failed_uncertain").to_bytes())
            before = v.records(), list(v.audit), list(v.admin.calls)
            if case == "recover-root": monkeypatch.setattr(h.os, "geteuid", lambda: 1000)
            with pytest.raises(ActivationRefused):
                v.backend.recover(expected_generation=8 if case == "recover-G" else 7,
                    expected_operation_id="e" * 32 if case == "recover-O" else ready.operation_id,
                    fresh_authenticated=case != "recover-auth")
            assert (v.records(), v.audit, v.admin.calls) == before
    else:
        composed = []
        if case == "enable-G":
            v.backend._prepare.prepare(expected_generation=7, authenticated=True)
            before = v.records()
            v.audit.clear()
            def forbidden(receipt: HomeActivationReceipt) -> None:
                composed.append(receipt)
                raise AssertionError('stale generation reached composition')
            monkeypatch.setattr(v.backend, '_compose', forbidden)
        if case == "enable-root": monkeypatch.setattr(h.os, "geteuid", lambda: 1000)
        with pytest.raises(ActivationRefused):
            v.backend.enable(expected_generation=8 if case == "enable-G" else 7,
                             authenticated=case != "enable-auth")
        assert not v.audit and not v.path(TRANSACTION_PATH).exists()
        assert composed == []
        if case == "enable-G": assert v.records() == before


@pytest.mark.parametrize("case", ["sidecar-reload", "sidecar-start", "source-after-sidecar"])
def test_post_intent_failure_retains_home_sidecar(venue: Venue, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = venue
    original = v.receipts._io.manager.daemon_reload
    def reload() -> None:
        txn = v.transactions.read_optional()
        if txn is not None and txn.effects[-1] == Effect("managed_services", "intent", {}):
            if case == "sidecar-reload": raise OSError("synthetic reload loss")
            if case == "source-after-sidecar": v.source.write_bytes(b"synthetic rotation")
        original()
    monkeypatch.setattr(v.receipts._io.manager, "daemon_reload", reload)
    # Only the target start should fail; Headscale start must complete first.
    if case == "sidecar-start":
        original_start = v.receipts._io.manager.start
        v.fail = None
        def start(name: str, **kw: Any) -> None:
            original_start(name, **kw)
            if name == adapters._TARGET: raise OSError("synthetic start loss")
        monkeypatch.setattr(v.receipts._io.manager, "start", start)
    with pytest.raises(ActivationRefused):
        v.backend.enable(expected_generation=7, authenticated=True)
    assert v.receipts.read(expected_generation=7).phase == "failed_uncertain"
    txn = v.transactions.read_optional()
    assert txn.phase == "failed_uncertain" and txn.effects[-1] == Effect("managed_services", "intent", {})
    assert v.path(SIDECAR).read_bytes() == v.home
    assert not any(row[0][0] in ("stop", "restart", "disable") for row in v.audit)


def test_managed_done_and_joined_require_home_sidecar(venue: Venue) -> None:
    v = venue
    with observations(v):
        ready = v.backend.enable(expected_generation=7, authenticated=True)
        coordinator, _, _ = v.backend._compose(ready)
        before = v.records(), list(v.audit)
        v.path(SIDECAR).write_bytes(v.legacy)
        assert not coordinator._owner.verify("managed_services", ready)
        assert not coordinator._owner.verify("joined", ready)
        assert (v.records(), v.audit) == before
        v.path(SIDECAR).write_bytes(v.home)
        with v.backend._transactions.locked():
            assert coordinator._owner.verify("managed_services", ready)
            assert coordinator._owner.verify("joined", ready)


def test_competing_operation_refuses_without_effect(venue: Venue) -> None:
    v = venue
    with v.transactions.locked():
        with pytest.raises(ActivationRefused):
            v.backend.enable(expected_generation=7, authenticated=True)
    assert not v.audit and not v.path(ACTIVATION_PATH).exists()


@pytest.mark.parametrize("case", ["valid", "dropin", "reload", "foreign"])
def test_legacy_sidecar_preflight_stays_exact(venue: Venue, case: str) -> None:
    v = venue
    v.backend._prepare.prepare(expected_generation=7, authenticated=True)
    prepared = v.receipts.read(expected_generation=7)
    coordinator, _, _ = v.backend._compose(prepared)
    if case == "dropin": v.native.override["DropInPaths"] = "/etc/foreign.conf"
    if case == "reload": v.native.override["NeedDaemonReload"] = "yes"
    if case == "foreign": v.path(SIDECAR).write_bytes(v.legacy + b"\n# foreign")
    assert coordinator._owner.verify("preflight", prepared) is (case == "valid")
    assert v.transactions.read_optional() is None
    assert v.path(SIDECAR).read_bytes() == (v.legacy + b"\n# foreign" if case == "foreign" else v.legacy)
    assert len(v.audit) == 1 and v.audit[0][0] == ["daemon-reload"]


def crash_checkpoint(v: Venue, monkeypatch: pytest.MonkeyPatch, checkpoint: str) -> None:
    """Interrupt real forward work after the selected durable/effect boundary."""
    with monkeypatch.context() as mp:
        publish_txn = HomeActivationTransactionStore.publish
        publish_receipt = HomeActivationStore.publish
        start = v.receipts._io.manager.start

        def transaction(store: HomeActivationTransactionStore, value: Any, **kwargs: Any) -> None:
            publish_txn(store, value, **kwargs)
            if ((checkpoint == "preflight-intent" and value.effects == (Effect("preflight", "intent", {}),))
                    or (checkpoint == "credential-done" and value.effects[-1] == Effect("credential_staging", "done", {}))
                    or (checkpoint == "joined-activating" and value.phase == "joined")):
                raise Crash()

        def receipt(store: HomeActivationStore, value: HomeActivationReceipt, **kwargs: Any) -> None:
            publish_receipt(store, value, **kwargs)
            if checkpoint == "joined-joined" and value.phase == "joined":
                raise Crash()

        def service(name: str, **kwargs: Any) -> None:
            start(name, **kwargs)
            if checkpoint == "headscale-start" and name == adapters._HEADSCALE:
                raise Crash()

        mp.setattr(HomeActivationTransactionStore, "publish", transaction)
        mp.setattr(HomeActivationStore, "publish", receipt)
        mp.setattr(v.receipts._io.manager, "start", service)
        with observations(v), pytest.raises(Crash):
            v.backend.enable(expected_generation=7, authenticated=True)
    txn = v.transactions.read_optional()
    current = v.receipts.read(expected_generation=7)
    expected = {
        "preflight-intent": ("prepared", "activating", Effect("preflight", "intent", {})),
        "headscale-start": ("activating", "activating", Effect("headscale_start_verify", "intent", {})),
        "credential-done": ("activating", "activating", Effect("credential_staging", "done", {})),
        "joined-activating": ("activating", "joined", Effect("joined", "done", {})),
        "joined-joined": ("joined", "joined", Effect("joined", "done", {})),
    }
    assert (current.phase, txn.phase, txn.effects[-1]) == expected[checkpoint]


def forbid_reentry_work(v: Venue, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Count even read-only native/admin calls, including caught refusal errors."""
    calls: list[str] = []

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        calls.append("forbidden")
        raise AssertionError("fresh Enable attempted forward/native/admin/source work")

    monkeypatch.setattr(v.receipts._io, "_run", forbidden)
    monkeypatch.setattr(v.receipts._io.manager, "_run", forbidden)
    monkeypatch.setattr(adapters.home_admin, "mint_local_node", forbidden)
    monkeypatch.setattr(adapters.headscale_service, "preflight_ports", forbidden)
    for name in ("list_users", "create_user", "list_pre_auth_keys", "list_nodes"):
        monkeypatch.setattr(v.admin, name, forbidden)
    monkeypatch.setattr(h.HomeActivationPrepare, "prepare", forbidden)
    monkeypatch.setattr(h.HomeActivationCoordinator, "_source", forbidden)
    monkeypatch.setattr(h.HomeActivationOwner, "verify", forbidden)
    monkeypatch.setattr(h.HomeActivationOwner, "perform", forbidden)
    return calls


def unit_config_bytes(v: Venue) -> dict[str, bytes]:
    return {str(p.relative_to(v.root)): p.read_bytes()
            for directory in ("etc/happyranch", "etc/systemd/system", "etc/credstore")
            for p in v.path("/" + directory).rglob("*") if p.is_file() and not p.is_symlink()}


@pytest.mark.parametrize("checkpoint", ["preflight-intent", "headscale-start", "credential-done",
                                       "joined-activating", "joined-joined"])
@pytest.mark.parametrize("source_valid", [True, False])
def test_backend_crash_reentry_terminal_only(venue: Venue, monkeypatch: pytest.MonkeyPatch,
                                            checkpoint: str, source_valid: bool) -> None:
    v = venue
    crash_checkpoint(v, monkeypatch, checkpoint)
    if not source_valid:
        v.source.write_bytes(b"synthetic rotated source")
    before_units = unit_config_bytes(v)
    before_calls = list(v.audit), list(v.native.calls), list(v.admin.calls)
    calls = forbid_reentry_work(v, monkeypatch)
    published: list[str] = []
    original = HomeActivationStore._publish_record

    def publish(store: HomeActivationStore, path: str, data: bytes, **kwargs: Any) -> None:
        assert_locked(v)
        assert json.loads(data)["phase"] == "failed_uncertain"
        if path == ACTIVATION_PATH:
            assert v.transactions.read_optional().phase == "failed_uncertain"
        original(store, path, data, **kwargs)
        published.append(path)

    monkeypatch.setattr(HomeActivationStore, "_publish_record", publish)
    fresh = h.HomeActivationBackend(io=v.receipts._io)
    with pytest.raises(ActivationRefused):
        fresh.enable(expected_generation=7, authenticated=True)
    assert v.transactions.read_optional().phase == "failed_uncertain"
    assert v.receipts.read(expected_generation=7).phase == "failed_uncertain"
    assert published == [TRANSACTION_PATH, ACTIVATION_PATH]
    terminal = v.records()
    with pytest.raises(ActivationRefused):
        h.HomeActivationBackend(io=v.receipts._io).enable(expected_generation=7, authenticated=True)
    assert v.records() == terminal and published == [TRANSACTION_PATH, ACTIVATION_PATH]
    assert unit_config_bytes(v) == before_units
    assert (v.audit, v.native.calls, v.admin.calls) == before_calls and calls == []


@pytest.mark.parametrize("destination", [TRANSACTION_PATH, ACTIVATION_PATH])
def test_backend_reentry_marker_failure(venue: Venue, monkeypatch: pytest.MonkeyPatch,
                                       destination: str) -> None:
    v = venue
    crash_checkpoint(v, monkeypatch, "headscale-start")
    before = v.records()
    units = unit_config_bytes(v)
    calls = forbid_reentry_work(v, monkeypatch)
    attempts: list[str] = []
    original = HomeActivationStore._publish_record

    def publish(store: HomeActivationStore, path: str, data: bytes, **kwargs: Any) -> None:
        assert_locked(v)
        attempts.append(path)
        if path == destination:
            raise OSError("synthetic still-failing terminal publication")
        original(store, path, data, **kwargs)

    monkeypatch.setattr(HomeActivationStore, "_publish_record", publish)
    for _ in range(2):
        with pytest.raises(ActivationRefused):
            h.HomeActivationBackend(io=v.receipts._io).enable(expected_generation=7, authenticated=True)
        assert v.records()[0] == before[0]
        if destination == TRANSACTION_PATH:
            assert v.records() == before
        else:
            assert v.transactions.read_optional().phase == "failed_uncertain"
            assert v.transactions.read_optional().effects[-1] == Effect("headscale_start_verify", "intent", {})
        assert unit_config_bytes(v) == units and calls == []
    assert attempts == ([TRANSACTION_PATH, TRANSACTION_PATH] if destination == TRANSACTION_PATH
                        else [TRANSACTION_PATH, ACTIVATION_PATH, ACTIVATION_PATH])


@pytest.mark.parametrize("case", ["ready", "failed", "stale-G", "mismatched-G", "mismatched-O",
    "older-failed", "receipt-pending", "txn-pending", "unsafe-receipt", "unknown-txn", "missing-txn"])
def test_backend_existing_pair_refusal(venue: Venue, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = venue
    if case == "ready":
        with observations(v):
            v.backend.enable(expected_generation=7, authenticated=True)
    else:
        crash_checkpoint(v, monkeypatch, "headscale-start")
        txn = v.transactions.read_optional()
        receipt = v.receipts.read(expected_generation=7)
        if case == "failed":
            put(v.path(TRANSACTION_PATH), replace(txn, phase="failed_uncertain").to_bytes())
            put(v.path(ACTIVATION_PATH), replace(receipt, phase="failed_uncertain").to_bytes())
        if case == "mismatched-G":
            put(v.path(TRANSACTION_PATH), replace(txn, activation_generation=6).to_bytes())
        if case == "mismatched-O":
            put(v.path(TRANSACTION_PATH), replace(txn, operation_id="e" * 32).to_bytes())
        if case == "older-failed":
            put(v.path(TRANSACTION_PATH), replace(txn, activation_generation=6, phase="failed_uncertain").to_bytes())
            put(v.path(ACTIVATION_PATH), replace(receipt, phase="prepared").to_bytes())
        if case.endswith("pending"):
            path = v.path(ACTIVATION_PATH if case == "receipt-pending" else TRANSACTION_PATH)
            path.with_name("." + path.name + ".pending").write_bytes(b"uncertain")
        if case == "unsafe-receipt":
            v.path(ACTIVATION_PATH).chmod(0o644)
        if case == "unknown-txn":
            v.path(TRANSACTION_PATH).write_bytes(b"{}")
        if case == "missing-txn":
            v.path(TRANSACTION_PATH).unlink()
    before, units = v.records(), unit_config_bytes(v)
    pending = {p.name: p.read_bytes() for p in v.path("/var/lib/happyranch-remote-access").glob(".*.pending")}
    calls = forbid_reentry_work(v, monkeypatch)
    for _ in range(2):
        with pytest.raises(ActivationRefused):
            h.HomeActivationBackend(io=v.receipts._io).enable(
                expected_generation=8 if case == "stale-G" else 7, authenticated=True)
        assert v.records() == before and unit_config_bytes(v) == units and calls == []
        assert {p.name: p.read_bytes() for p in v.path("/var/lib/happyranch-remote-access").glob(".*.pending")} == pending


def test_backend_prepared_without_txn(venue: Venue, monkeypatch: pytest.MonkeyPatch) -> None:
    v = venue
    v.backend._prepare.prepare(expected_generation=7, authenticated=True)
    prepared = v.receipts.read(expected_generation=7)
    assert v.transactions.read_optional() is None

    def prepare(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("existing prepared receipt must not run Prepare")

    monkeypatch.setattr(h.HomeActivationPrepare, "prepare", prepare)
    with observations(v):
        ready = h.HomeActivationBackend(io=v.receipts._io).enable(expected_generation=7, authenticated=True)
    assert ready.phase == "ready"
    assert (ready.activation_generation, ready.operation_id) == (7, prepared.operation_id)


@pytest.mark.parametrize('case', ['ready', 'failed', 'half-published', 'rollover',
                                 'unmarked-joined', 'missing-txn', 'mismatched-operation', 'live-key-no-node'])
def test_private_helper_enable_persists_ready_without_activation_replay(
        venue: Venue, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = venue
    lifecycle = h.HelperLifecycleBackend(v.backend._io)
    expected = lifecycle.capture('Enable', v.prepared.release_uid)
    assert json.loads(expected)['generation'] == 0
    with observations(v) as requests:
        assert lifecycle.dispatch('Enable', v.prepared.release_uid, 'enable', expected) == {
            'outcome': 'ready', 'residue': []}
        ready = v.receipts.read(expected_generation=0)
        assert ready.phase == 'ready' and ready.local_node_stable_id == 'self-stable'
        assert ready.operation_id != '0' * 32 and requests
        before = list(v.audit)
        policy_before = v.path('/etc/happyranch/policy.json').read_bytes()
        observed = lifecycle.capture('Enable', v.prepared.release_uid)
        assert lifecycle.dispatch('Enable', v.prepared.release_uid, 'enable', observed, deadline=time.monotonic() + 480)['outcome'] == 'ready'
        assert v.receipts.read(expected_generation=0) == ready and v.audit == before
        assert v.path('/etc/happyranch/policy.json').read_bytes() == policy_before
        if case == 'ready':
            v.source.write_bytes(b'synthetic source-token rotation')
            with pytest.raises(h.EnablePreparationRefused) as caught:
                lifecycle.dispatch('Enable', v.prepared.release_uid, 'enable', observed, deadline=time.monotonic() + 480)
            assert caught.value.category == 'ready-restart-failed-turn-off'
            assert v.receipts.read(expected_generation=0) == ready and v.audit == before
            return

        failed = replace(ready, phase='failed_uncertain')
        txn = replace(v.transactions.read_optional(), phase='failed_uncertain')
        put(v.path(ACTIVATION_PATH), failed.to_bytes())
        put(v.path(TRANSACTION_PATH), txn.to_bytes())
        if case == 'half-published':
            publish = HomeActivationStore._publish_record
            def crash(store: HomeActivationStore, path: str, *args: Any, **kwargs: Any) -> None:
                if path == ACTIVATION_PATH:
                    raise Crash()
                publish(store, path, *args, **kwargs)
            with monkeypatch.context() as patch:
                patch.setattr(HomeActivationStore, '_publish_record', crash)
                with pytest.raises(Crash):
                    v.backend.recover(expected_generation=0, expected_operation_id=ready.operation_id,
                                      fresh_authenticated=True)
            assert v.receipts.read(expected_generation=0) == failed
            txn = v.transactions.read_optional()
            assert txn.phase == 'joined' and txn.recovery_observation is not None
        if case == 'rollover':
            monkeypatch.setattr(v.admin, 'list_pre_auth_keys', lambda **kw: ())
            v.admin.nodes = ()
        if case == 'unmarked-joined':
            put(v.path(TRANSACTION_PATH), replace(txn, phase='joined').to_bytes())
        if case == 'missing-txn':
            v.path(TRANSACTION_PATH).unlink()
        if case == 'mismatched-operation':
            put(v.path(TRANSACTION_PATH), replace(txn, operation_id='e' * 32).to_bytes())
        if case == 'live-key-no-node':
            v.admin.key = replace(v.admin.key, used=False)
            v.admin.nodes = ()

        effects: list[str] = []
        def forbidden(*args: Any, **kwargs: Any) -> None:
            effects.append('replayed')
            raise AssertionError('mounted recovery must not replay lifecycle effects')
        monkeypatch.setattr(h.HomeActivationOwner, 'perform', forbidden)
        monkeypatch.setattr(adapters.home_admin, 'mint_local_node', forbidden)
        monkeypatch.setattr(adapters.headscale_service, 'preflight_ports', forbidden)
        records, units = v.records(), unit_config_bytes(v)
        observed = lifecycle.capture('Enable', v.prepared.release_uid)
        if case == 'live-key-no-node':
            with pytest.raises(h.EnablePreparationRefused) as caught:
                lifecycle.dispatch('Enable', v.prepared.release_uid, 'enable', observed, deadline=time.monotonic() + 480)
            assert caught.value.category == 'activation-retry-later'
            assert v.records() == records
        elif case in ('unmarked-joined', 'missing-txn', 'mismatched-operation'):
            with pytest.raises(ActivationRefused):
                lifecycle.dispatch('Enable', v.prepared.release_uid, 'enable', observed, deadline=time.monotonic() + 480)
            assert v.records() == records
        else:
            phase = 'prepared' if case == 'rollover' else 'ready'
            assert lifecycle.dispatch('Enable', v.prepared.release_uid, 'enable', observed, deadline=time.monotonic() + 480) == {
                'outcome': phase, 'residue': []}
            recovered = v.receipts.read(expected_generation=1 if case == 'rollover' else 0)
            assert recovered.phase == phase
            if case == 'rollover':
                assert recovered.operation_id != ready.operation_id
                assert recovered.local_node_stable_id is None and recovered.home_endpoint is None
                assert v.transactions.read_optional() == txn
            else:
                assert recovered == ready
                assert v.transactions.read_optional().phase == 'joined'
                assert v.transactions.read_optional().recovery_observation is not None
                if case == 'half-published':
                    assert v.transactions.read_optional() == txn
        assert v.audit == before and effects == [] and unit_config_bytes(v) == units


def rollover_after_lost_reply(v: Venue, monkeypatch: pytest.MonkeyPatch) -> HomeActivationReceipt:
    """Real B4 failure and B7; only native reply/admin inventory are simulated."""
    generation = v.receipts.current().activation_generation if v.receipts.current() else 7
    start = v.receipts._io.manager.start
    def lost(name: str, **kwargs: Any) -> None:
        start(name, **kwargs)
        if name == adapters._TARGET:
            raise OSError("synthetic lost target-start reply")
    with monkeypatch.context() as patch:
        patch.setattr(v.receipts._io.manager, "start", lost)
        with observations(v), pytest.raises(ActivationRefused):
            v.backend.enable(expected_generation=generation, authenticated=True)
    failed = v.receipts.read(expected_generation=generation)
    assert failed.phase == "failed_uncertain"
    old = v.transactions.read_optional()
    assert next(e for e in old.effects if e.name == "home_config").state == "done"
    invite = v.path('/etc/happyranch/invite-issuer.json').read_bytes()
    live = unit_config_bytes(v)
    enrollment = v.path('/etc/happyranch/enrollment.key')
    link = v.path('/etc/credstore/happyranch-tsnet-enrollment')
    assert enrollment.is_file() and link.is_symlink()
    with monkeypatch.context() as patch:
        patch.setattr(v.admin, "list_pre_auth_keys", lambda **kw: ())
        nodes = v.admin.nodes
        v.admin.nodes = ()
        prepared = v.backend.recover(expected_generation=generation,
            expected_operation_id=failed.operation_id, fresh_authenticated=True)
        v.admin.nodes = nodes
    assert prepared.phase == "prepared" and prepared.activation_generation == generation + 1
    assert prepared.member_digests == failed.member_digests
    assert v.transactions.read_optional() == old
    assert unit_config_bytes(v) == {key: value for key, value in live.items()
                                   if key != 'etc/happyranch/enrollment.key'}
    assert v.path('/etc/happyranch/invite-issuer.json').read_bytes() == invite
    assert not enrollment.exists() and not link.is_symlink()
    v.admin.key = replace(v.admin.key, used=False)
    return prepared


@pytest.mark.parametrize("double", [False, True])
def test_b7_live_config_rollover_reaches_ready(venue: Venue, monkeypatch: pytest.MonkeyPatch, double: bool) -> None:
    v = venue
    prepared = rollover_after_lost_reply(v, monkeypatch)
    if double:
        # Next generation fails at headscale start, before home_config intent.
        start = v.receipts._io.manager.start
        def lost(name: str, **kwargs: Any) -> None:
            start(name, **kwargs)
            if name == adapters._HEADSCALE:
                raise OSError("synthetic early lost reply")
        with monkeypatch.context() as patch:
            patch.setattr(v.receipts._io.manager, "start", lost)
            with pytest.raises(ActivationRefused):
                v.backend.enable(expected_generation=8, authenticated=True)
        failed = v.receipts.read(expected_generation=8)
        assert failed.phase == "failed_uncertain"
        assert all(e.name != "home_config" for e in v.transactions.read_optional().effects)
        with monkeypatch.context() as patch:
            patch.setattr(v.admin, "list_pre_auth_keys", lambda **kw: ())
            nodes, v.admin.nodes = v.admin.nodes, ()
            prepared = v.backend.recover(expected_generation=8,
                expected_operation_id=failed.operation_id, fresh_authenticated=True)
            v.admin.nodes = nodes
        assert prepared.phase == "prepared" and prepared.activation_generation == 9
    invite = v.path('/etc/happyranch/invite-issuer.json').read_bytes()
    retained = v.transactions.read_optional()
    replacements = []
    publish = HomeActivationTransactionStore._publish_record
    def replace_at_intent(store: Any, path: str, data: bytes, **kwargs: Any) -> None:
        raw = json.loads(data)
        if (path == TRANSACTION_PATH and raw['activation_generation'] == prepared.activation_generation
                and raw['effects'] == [dict(name='preflight', state='intent', member_digests={})]):
            assert store.read_optional() == retained and kwargs['expected'] == retained
            replacements.append(raw['operation_id'])
        publish(store, path, data, **kwargs)
    monkeypatch.setattr(HomeActivationTransactionStore, '_publish_record', replace_at_intent)
    with observations(v):
        ready = h.HomeActivationBackend(io=v.receipts._io).enable(
            expected_generation=prepared.activation_generation, authenticated=True)
    assert ready.phase == "ready" and ready.activation_generation == (9 if double else 8)
    assert ready.home_endpoint == "100.64.0.10:443"
    sidecar = json.loads(v.path('/etc/happyranch/sidecar.json').read_bytes())
    assert sidecar['home_binding']['activation_generation'] == ready.activation_generation
    assert v.path('/etc/happyranch/invite-issuer.json').read_bytes() == invite
    assert ready.member_digests == prepared.member_digests
    assert replacements == [prepared.operation_id]
    txn = v.transactions.read_optional()
    assert txn.matches(ready) and txn.phase == 'joined'
    assert not v.path('/etc/happyranch/enrollment.key').exists()
    assert not v.path('/etc/credstore/happyranch-tsnet-enrollment').is_symlink()


@pytest.mark.parametrize("case", ["same-G", "future-G", "unknown-G", "boolean-G", "negative-G", "float-G", "foreign-tail",
    "strip-mismatch", "connector-mismatch", "old-digest", "old-G", "old-intent", "pending", "custody",
    "activating-receipt", "joined-receipt", "ready-receipt"])
def test_b7_live_config_rollover_refuses_without_effects(
        venue: Venue, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    from runtime.remote_access.home_live_config import HomeLiveConfigOwner
    v = venue
    prepared = rollover_after_lost_reply(v, monkeypatch)
    path = v.path('/etc/happyranch/sidecar.json')
    data = path.read_bytes()
    if case in ("same-G", "future-G", "unknown-G", "boolean-G", "negative-G", "float-G", "foreign-tail"):
        replacement = {"same-G": b'8', "future-G": b'9', "unknown-G": b'null',
                       "boolean-G": b'true', "negative-G": b'-1', "float-G": b'7.0',
                       "foreign-tail": b'7,"foreign":true'}[case]
        path.write_bytes(data.replace(b'"activation_generation":7', b'"activation_generation":' + replacement))
    if case == "strip-mismatch": path.write_bytes(b' ' + data)
    if case == "connector-mismatch":
        connector = v.path('/etc/happyranch/connector.json')
        connector.write_bytes(connector.read_bytes() + b' ')
    if case in ("old-digest", "old-G", "old-intent"):
        txn = v.transactions.read_optional()
        if case == "old-G": txn = replace(txn, activation_generation=6)
        else:
            effect = next(e for e in txn.effects if e.name == 'home_config')
            effects = list(txn.effects)
            if case == "old-digest":
                effects[effects.index(effect)] = replace(effect,
                    member_digests={key: 'a' * 64 for key in effect.member_digests})
            else:
                effects = effects[:effects.index(effect)] + [Effect('home_config', 'intent', {})]
            txn = replace(txn, effects=tuple(effects))
        put(v.path(TRANSACTION_PATH), txn.to_bytes())
    if case == "pending": put(path.with_name('.sidecar.json.pending'), b'synthetic pending')
    if case == "custody": path.chmod(0o666)
    if case.endswith('-receipt'):
        phase = case.split('-')[0]
        prepared = replace(prepared, phase=phase, **(dict(local_node_stable_id='self-stable',
            home_endpoint='100.64.0.10:443') if phase == 'ready' else {}))
        put(v.path(ACTIVATION_PATH), prepared.to_bytes())
    before = {str(p): (p.read_bytes(), p.stat().st_mode, p.stat().st_mtime_ns)
              for p in v.root.rglob('*') if p.is_file()}
    calls = len(v.native.calls)
    # Observe actual write attempts, including ephemeral pending entries.
    from scripts.test_installer_token_custody import home_unit_writes
    writes = home_unit_writes(monkeypatch, v.root)
    config = HomeLiveConfigOwner(io=v.receipts._io, expected_generation=8,
                                expected_operation_id=prepared.operation_id)
    assert not config.verify('preflight', prepared), case
    assert writes == []
    assert {str(p): (p.read_bytes(), p.stat().st_mode, p.stat().st_mtime_ns)
            for p in v.root.rglob('*') if p.is_file()} == before
    assert all(call[1] == 'show' for call in v.native.calls[calls:])


@pytest.mark.parametrize('case', ['same-G', 'future-G', 'active-txn', 'same-operation',
    'release_uid', 'home_id', 'control_plane_id', 'connector_id', 'ca_der_sha256', 'dial_ip',
    'activating-receipt', 'joined-receipt', 'ready-receipt', 'matching'])
def test_b7_backend_pair_refuses_without_forward_effects(
        venue: Venue, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = venue
    prepared = rollover_after_lost_reply(v, monkeypatch)
    txn = v.transactions.read_optional()
    if case in ('same-G', 'future-G'):
        txn = replace(txn, activation_generation=8 if case == 'same-G' else 9)
    if case == 'active-txn': txn = replace(txn, phase='activating')
    if case == 'same-operation': txn = replace(txn, operation_id=prepared.operation_id)
    if case in h.IDENTITY_KEYS:
        value = {'release_uid': prepared.release_uid + 1, 'ca_der_sha256': 'a' * 64,
                 'dial_ip': '192.168.1.41'}.get(case, 'foreign')
        txn = replace(txn, **{case: value})
    if case.endswith('-receipt'):
        phase = case.split('-')[0]
        prepared = replace(prepared, phase=phase, **(dict(local_node_stable_id='self-stable',
            home_endpoint='100.64.0.10:443') if phase == 'ready' else {}))
        put(v.path(ACTIVATION_PATH), prepared.to_bytes())
    if case == 'matching':
        txn = replace(txn, activation_generation=prepared.activation_generation,
                      operation_id=prepared.operation_id)
    put(v.path(TRANSACTION_PATH), txn.to_bytes())
    before, units = v.records(), unit_config_bytes(v)
    native, admin = list(v.native.calls), list(v.admin.calls)
    calls = forbid_reentry_work(v, monkeypatch)
    from scripts.test_installer_token_custody import home_unit_writes
    writes = home_unit_writes(monkeypatch, v.root)
    with pytest.raises(ActivationRefused):
        v.backend.enable(expected_generation=8, authenticated=True)
    if case == 'matching':
        # Ruling 17 permits only a terminal receipt marker, never forward work.
        assert v.receipts.read(expected_generation=8) == replace(prepared, phase='failed_uncertain')
        assert v.transactions.read_optional() == txn
        # One write-open plus fchown/fchmod on that same pending inode.
        assert writes == ['var/lib/happyranch-remote-access/.home-activation.json.pending'] * 3
    else:
        assert v.records() == before and writes == []
    assert unit_config_bytes(v) == units and calls == []
    assert v.native.calls == native and v.admin.calls == admin


@pytest.mark.parametrize('state', ['inactive', 'failed', 'activating', 'deactivating'])
def test_thr327_disable_transitional_owned_only(composition: Any, state: str) -> None:
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    v.observers.close()
    v.states[adapters._SIDECAR] = state
    assert v.io.inventory().state == ('manual-install-conflict' if state in ('activating', 'deactivating') else 'owned-activated')
    expected = v.lifecycle.capture('Disable', os.getuid())
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected,
                                revoke_succeeded=True)['outcome'] == 'off'
    assert v.receipts.current() is None


@pytest.mark.parametrize('stopped', [adapters._HEADSCALE, adapters._TARGET, adapters._CONNECTOR, 'both', 'start-limit-hit', 'socket-start-limit-hit', 'headscale-start-limit-hit'])
def test_thr327_ready_ordinary_restart(composition: Any, monkeypatch: pytest.MonkeyPatch, stopped: str) -> None:
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    ready = v.path(ACTIVATION_PATH).read_bytes()
    txn = v.path(TRANSACTION_PATH).read_bytes()
    calls = len(v.calls)
    if stopped in (adapters._TARGET, 'both'):
        v.observers.close()
        v.observers = ExitStack()
    if stopped == adapters._CONNECTOR: v.states[adapters._CONNECTOR] = 'inactive'
    if stopped in (adapters._HEADSCALE, 'both'): v.states[adapters._HEADSCALE] = 'inactive'
    if stopped in (adapters._TARGET, 'both'):
        for name in (adapters._TARGET, adapters._CONNECTOR, adapters._SIDECAR): v.states[name] = 'inactive'
    failed_unit = (adapters._HEADSCALE if stopped == 'headscale-start-limit-hit' else
                   'happyranch-release-verifier.socket' if stopped == 'socket-start-limit-hit' else adapters._SIDECAR)
    if stopped in ('start-limit-hit', 'socket-start-limit-hit', 'headscale-start-limit-hit'):
        v.states[failed_unit] = 'failed'
        native = v.io.manager._run
        def start_limited(args: list[str], **kw: Any) -> tuple[int, str]:
            if args[:3] == ['systemctl', 'start', failed_unit] and v.states[failed_unit] == 'failed':
                return 1, ''
            return native(args, **kw)
        monkeypatch.setattr(v.io.manager, '_run', start_limited)
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    assert v.path(ACTIVATION_PATH).read_bytes() == ready and v.path(TRANSACTION_PATH).read_bytes() == txn
    assert len(v.mints) == 1
    if stopped in ('start-limit-hit', 'socket-start-limit-hit', 'headscale-start-limit-hit'):
        assert v.calls[calls:] == [['reset-failed', failed_unit], ['start', failed_unit]]
        assert v.states[failed_unit] == 'active'
    else:
        assert all(call[0] == 'start' for call in v.calls[calls:])
    assert v.states[adapters._HEADSCALE] == v.states[adapters._TARGET] == 'active'


@pytest.mark.parametrize('legacy', [False, True])
@pytest.mark.parametrize(('target_active', 'timer_start'), [
    (False, 'active'), (True, 'active'), (True, 'failed'), (True, 'unverified'),
    (True, 'running'), (True, 'in-flight'), (True, 'renewal-failed'),
    (True, 'timer-failed'), (True, 'foreign'), (True, 'mislinked'),
])
def test_thr327_ready_repairs_policy_unit_and_timer(
        composition: Any, monkeypatch: pytest.MonkeyPatch, legacy: bool,
        target_active: bool, timer_start: str) -> None:
    from runtime.remote_access import policy_renew_units as policy
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    service = v.path('/usr/lib/systemd/system/' + policy.SERVICE_NAME)
    if legacy: put(service, policy.render_previous_service().encode(), 0o644)
    link = v.path('/etc/systemd/system/happyranch-managed.target.wants/' + policy.TIMER_NAME)
    link.unlink()
    v.states[policy.TIMER_NAME] = 'inactive'
    settled = False
    if timer_start == 'in-flight':
        v.states[policy.TIMER_NAME] = 'active'
        v.states[policy.SERVICE_NAME] = 'activating'
    if not target_active:
        v.observers.close()
        v.observers = ExitStack()
        for name in (adapters._TARGET, adapters._CONNECTOR, adapters._SIDECAR):
            v.states[name] = 'inactive'
    native = v.io.manager._run
    def run(args: list[str], **kwargs: Any) -> tuple[int, str]:
        if args[:3] == ['systemctl', 'start', policy.TIMER_NAME]:
            assert_locked(v)
            if timer_start in ('failed', 'unverified'):
                return (1 if timer_start == 'failed' else 0), ''
        code, output = native(args, **kwargs)
        if args[:3] == ['systemctl', 'start', policy.TIMER_NAME]:
            if timer_start in ('running', 'in-flight', 'renewal-failed'):
                v.states[policy.SERVICE_NAME] = 'failed' if timer_start == 'renewal-failed' else 'activating'
            if timer_start == 'timer-failed':
                v.states[policy.TIMER_NAME] = 'failed'
        if (args[:3] == ['systemctl', 'show', policy.TIMER_NAME]
                and timer_start in ('running', 'in-flight', 'renewal-failed') and not settled):
            output = output.replace('SubState=waiting', 'SubState=running')
        if args[:3] == ['systemctl', 'show', policy.SERVICE_NAME]:
            if v.states.get(policy.SERVICE_NAME) == 'activating':
                output = output.replace('SubState=dead', 'SubState=start')
            if timer_start == 'foreign':
                output = output.replace('Names=' + policy.SERVICE_NAME, 'Names=foreign.service')
        if args[:3] == ['systemctl', 'show', policy.TIMER_NAME] and timer_start == 'mislinked':
            output = output.replace('Unit=' + policy.SERVICE_NAME, 'Unit=foreign.service')
        return code, output
    monkeypatch.setattr(v.io.manager, '_run', run)
    calls = len(v.calls)
    ready, txn = v.path(ACTIVATION_PATH).read_bytes(), v.path(TRANSACTION_PATH).read_bytes()
    expected = v.lifecycle.capture('Enable', os.getuid())
    if timer_start not in ('active', 'running', 'in-flight') and target_active:
        with pytest.raises(h.EnablePreparationRefused) as failure:
            v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                 deadline=time.monotonic() + 480)
        assert failure.value.category == 'ready-restart-failed-turn-off'
        assert v.states[policy.TIMER_NAME] == {
            'renewal-failed': 'active', 'timer-failed': 'failed',
        }.get(timer_start, 'inactive')
    else:
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                    deadline=time.monotonic() + 480)['outcome'] == 'ready'
        running = timer_start in ('running', 'in-flight')
        assert v.io.manager.show_properties(policy.TIMER_NAME, ('ActiveState', 'SubState')) == {
            'ActiveState': 'active', 'SubState': 'running' if running else 'waiting'}
        assert v.lifecycle.policy_status(os.getuid()) == {'policy': 'renewing' if running else 'current'}
        assert v.lifecycle.setup_status(os.getuid()) == {'setup': 'ready'}
        if running:
            assert v.calls[calls:].count(['start', policy.TIMER_NAME]) == (0 if timer_start == 'in-flight' else 1)
            # Native observation settles after Enable has released its flock.
            with v.transactions.locked():
                v.states[policy.SERVICE_NAME] = 'inactive'
                settled = True
            assert v.io.manager.show_properties(policy.TIMER_NAME, ('ActiveState', 'SubState')) == {
                'ActiveState': 'active', 'SubState': 'waiting'}
        assert v.lifecycle.policy_status(os.getuid()) == {'policy': 'current'}
        assert v.lifecycle.setup_status(os.getuid()) == {'setup': 'ready'}
        if not target_active:
            assert v.calls[calls:].index(['enable', policy.TIMER_NAME]) < v.calls[calls:].index(['start', adapters._TARGET])
    assert service.read_bytes() == policy.render_service().encode()
    if timer_start in ('foreign', 'mislinked'):
        assert not link.is_symlink()
        assert ['enable', policy.TIMER_NAME] not in v.calls[calls:]
        assert ['start', policy.TIMER_NAME] not in v.calls[calls:]
    else:
        assert link.is_symlink() and link.readlink() == Path('../' + policy.TIMER_NAME)
    assert v.path(ACTIVATION_PATH).read_bytes() == ready and v.path(TRANSACTION_PATH).read_bytes() == txn
    assert len(v.mints) == 1


@pytest.mark.parametrize('failed', [False, True])
def test_thr327_ready_connector_retry_upgrade(composition: Any, monkeypatch: pytest.MonkeyPatch, failed: bool) -> None:
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    unit = v.path('/etc/systemd/system/' + adapters._CONNECTOR)
    current = managed_units(v.io.layout, connector_config={'managed': {'profile': 'linux-managed-identity-v1'}})[adapters._CONNECTOR]
    previous = current.replace('StartLimitIntervalSec=0\n', 'StartLimitIntervalSec=300\n', 1).encode()
    # Independent digest of bda86a149's exact deb-layout managed rendering.
    assert hashlib.sha256(previous).hexdigest() == 'd620b41f37777518231d8b4e404529767d85f860e88c8af589087cf3515ce0e7'
    put(unit, previous, 0o644)
    if failed:
        v.states[adapters._CONNECTOR] = 'failed'
        v.states[adapters._SIDECAR] = 'inactive'
    native = v.io.manager._run
    def run(args: list[str], **kw: Any) -> tuple[int, str]:
        code, output = native(args, **kw)
        if args[:3] == ['systemctl', 'start', adapters._CONNECTOR]:
            # Native Upholds restarts its inactive sidecar after readiness.
            v.states[adapters._SIDECAR] = 'active'
        if failed and args[:3] == ['systemctl', 'show', adapters._CONNECTOR] and v.states[adapters._CONNECTOR] == 'failed':
            output = output.replace('Result=success', 'Result=timeout')
        return code, output
    monkeypatch.setattr(v.io.manager, '_run', run)
    ready, txn = v.path(ACTIVATION_PATH).read_bytes(), v.path(TRANSACTION_PATH).read_bytes()
    calls = len(v.calls)
    # Read-only capture recognizes historical bytes without changing them.
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert unit.read_bytes() == previous and len(v.calls) == calls
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    assert 'StartLimitIntervalSec=0\n' in unit.read_text()
    assert unit.read_bytes() == current.encode()
    assert ['daemon-reload'] in v.calls[calls:]
    if failed:
        assert v.calls[calls:].index(['daemon-reload']) < v.calls[calls:].index(['reset-failed', adapters._CONNECTOR])
        assert v.states[adapters._CONNECTOR] == v.states[adapters._SIDECAR] == 'active'
    assert v.path(ACTIVATION_PATH).read_bytes() == ready and v.path(TRANSACTION_PATH).read_bytes() == txn
    assert len(v.mints) == 1


@pytest.mark.parametrize('minted', [False, True])
def test_thr327_failed_enable_recovery_without_replay(composition: Any, monkeypatch: pytest.MonkeyPatch, minted: bool) -> None:
    v = composition
    perform = adapters.HomeActivationOwner.perform
    def fail(owner: Any, effect: str, receipt: Any, credential: Any) -> None:
        if effect == ('managed_services' if minted else 'db_users'):
            raise OSError('synthetic pre-mint or post-mint interruption')
        perform(owner, effect, receipt, credential)
    with monkeypatch.context() as patch:
        patch.setattr(adapters.HomeActivationOwner, 'perform', fail)
        with pytest.raises(ActivationRefused):
            v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                 deadline=time.monotonic() + 480)
    assert v.receipts.current().phase == 'failed_uncertain'
    if not minted:
        monkeypatch.setattr(v.admin, 'list_pre_auth_keys', lambda **kw: ())
        def absent_window(*args: Any, **kwargs: Any) -> Any:
            raise adapters.home_admin.NodeWindowAbsent('refused')
        monkeypatch.setattr(adapters.home_admin, 'read_local_node_window', absent_window)
    before = len(v.mints), list(v.calls)
    if minted:
        with pytest.raises(h.EnablePreparationRefused) as error:
            v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                 deadline=time.monotonic() + 480)
        assert error.value.category == 'activation-retry-later'
    else:
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                    deadline=time.monotonic() + 480)['outcome'] == 'prepared'
    assert v.receipts.current().phase == ('failed_uncertain' if minted else 'prepared')
    assert (len(v.mints), v.calls) == before


def test_thr327_failed_revoke_retained_state_has_no_existing_exit(composition: Any) -> None:
    v = composition
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    v.observers.close()
    expected = v.lifecycle.capture('Disable', os.getuid())
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
    with pytest.raises(adapters.headscale_service.HeadscaleServiceError):
        v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected, revoke_succeeded=False)
    before, calls = staged_inventory(v.fixture), list(v.calls)
    for method in ('Enable', 'ReplaceFailed'):
        with pytest.raises(Exception):
            v.lifecycle.capture(method, os.getuid())
    with pytest.raises(Exception):
        v.io.uninstall(purge=True)
    assert staged_inventory(v.fixture) == before and v.calls == calls


@pytest.mark.parametrize('mode', ['timer-release', 'timer-timeout', 'fresh-auth', 'guarded-retry', 'ordinary'])
def test_renewal_activation_lock_contention(composition: Any, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    v = composition
    v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    root = v.path('/var/lib/happyranch-remote-access')
    holder = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
    before = staged_inventory(v.fixture)
    invoked = []
    renew = v.io._renew_policy_locked
    def renewal(*, fresh_auth: bool) -> None:
        assert_locked(v)
        invoked.append(fresh_auth)
        renew(fresh_auth=fresh_auth)
    monkeypatch.setattr(v.io, '_renew_policy_locked', renewal)
    def forbidden() -> None:
        pytest.fail('fresh capture callback executed without the activation lock')
    release = threading.Timer(0.5, lambda: fcntl.flock(holder, fcntl.LOCK_UN))
    if mode == 'timer-release':
        release.start()
    started = time.monotonic()
    try:
        if mode == 'timer-release':
            v.io.renew_policy()
        else:
            with pytest.raises(HomeActivationError, match='^state$'):
                if mode == 'ordinary':
                    with v.transactions.locked():
                        pytest.fail('ordinary caller bypassed held lock')
                else:
                    v.io.renew_policy(fresh_auth=mode == 'fresh-auth',
                        _before_renew=forbidden if mode == 'guarded-retry' else None)
        elapsed = time.monotonic() - started
    finally:
        if mode == 'timer-release':
            release.join(timeout=2)
            assert not release.is_alive()
        os.close(holder)
    if mode == 'timer-release':
        assert 0.4 <= elapsed < 3.0 and invoked == [False]
    elif mode == 'timer-timeout':
        assert 19.7 <= elapsed < 23.0 and invoked == []
        assert staged_inventory(v.fixture) == before
    else:
        assert elapsed < 0.3 and invoked == []
        assert staged_inventory(v.fixture) == before


@pytest.mark.parametrize(('name', 'case'), [
    (adapters._SIDECAR, case) for case in ('owned', 'absent', 'MainPID', 'ControlPID', 'ControlGroup', 'Job',
                                        'foreign', 'bytes', 'dropin', 'absent-cgroup')
] + [
    ('happyranch-release-verifier.socket', case) for case in
    ('owned', 'absent', 'ControlPID', 'ControlGroup', 'Job', 'ActiveState', 'SubState', 'foreign', 'bytes', 'dropin', 'absent-cgroup')
] + [(adapters._TARGET, case) for case in ('owned', 'absent', 'Job')])
def test_thr327_failed_unit_reset_proof(composition: Any, monkeypatch: pytest.MonkeyPatch, name: str, case: str) -> None:
    """Real installer proof observes owned bytes and the native reset boundary."""
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    v.states[name] = v.states['foreign.service'] = 'failed'
    fragment = v.path('/etc/systemd/system/' + name)
    if case.startswith('absent'):
        fragment.unlink()
        v.path('/etc/systemd/system/multi-user.target.wants/' + adapters._TARGET).unlink()
        v.path('/etc/systemd/system/happyranch-managed.target.wants/happyranch-release-verifier.socket').unlink()

    if case == 'bytes': fragment.write_bytes(fragment.read_bytes() + b'# foreign\n')
    if case == 'dropin':
        override = fragment.with_name(name + '.d')
        override.mkdir(mode=0o755)
        put(override / 'foreign.conf', b'[Service]\n', 0o644)
    native = v.io.manager._run
    guards = []
    def run(args: list[str], **kw: Any) -> tuple[int, str]:
        code, output = native(args, **kw)
        if args[:3] == ['systemctl', 'show', name]:
            if case in ('MainPID', 'ControlPID', 'ControlGroup', 'Job'):
                output = output.replace(case + '=' + {'MainPID': '0', 'ControlPID': '0', 'ControlGroup': '', 'Job': ''}[case],
                                        case + '=' + ('42' if case.endswith('PID') else '/live' if case == 'ControlGroup' else '42 start'))
            if '--property=SubState' in args and case in ('ActiveState', 'SubState'):
                output = output.replace(case + '=failed', case + '=' + ('active' if case == 'ActiveState' else 'running'))
            if case == 'foreign': output = output.replace('FragmentPath=' + str(fragment), 'FragmentPath=/foreign.service')
            if case == 'absent-cgroup': output = output.replace('ControlGroup=', 'ControlGroup=/live')
        if args[:3] == ['systemctl', 'reset-failed', name]:
            assert guards and v.receipts.current().phase == 'ready'
        return code, output
    monkeypatch.setattr(v.io.manager, '_run', run)
    calls = len(v.calls)
    from runtime.remote_access.installer import InstallerError, UNITS
    with v.transactions.locked():
        if case in ('owned', 'absent'):
            try:
                v.io._reset_failed_home_units(require=lambda: guards.append(True))
            except InstallerError as error:
                pytest.fail(f'fixed quiescent unit reset refused: {error}')
            assert v.io.manager.show_properties(name, ('ActiveState', 'SubState')) == dict(ActiveState='inactive', SubState='dead')
        else:
            with pytest.raises(InstallerError):
                v.io._reset_failed_home_units(require=lambda: guards.append(True))
    resets = [call for call in v.calls[calls:] if call[0] == 'reset-failed']
    assert resets == ([['reset-failed', name]] if case in ('owned', 'absent') else [])
    assert all(call[1] in UNITS for call in resets)
    assert v.states['foreign.service'] == 'failed'


@pytest.mark.parametrize(('failed_unit', 'reset'), [
    (name, reset) for name in (adapters._SIDECAR, 'happyranch-release-verifier.socket', adapters._HEADSCALE)
    for reset in ('ok', 'error', 'still-failed')
] + [(adapters._HEADSCALE, proof) for proof in (
    'MainPID', 'ControlPID', 'ControlGroup', 'Job', 'Id', 'Names', 'FragmentPath',
    'DropInPaths', 'NeedDaemonReload', 'LoadState', 'SubState',
    'missing-MainPID', 'missing-ControlPID', 'missing-ControlGroup', 'after-Job', 'after-active')])
def test_thr327_failed_restart_turn_off_enable(composition: Any, monkeypatch: pytest.MonkeyPatch, reset: str, failed_unit: str) -> None:
    """Exercise the advice path with a marker retained across verified stop."""
    from runtime.remote_access.installer import UNITS
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    units = {name: (v.path('/etc/systemd/system/' + name).stat().st_ino,
                   v.path('/etc/systemd/system/' + name).read_bytes()) for name in UNITS}
    v.states[failed_unit] = 'failed'
    native = v.io.manager._run
    def run(args: list[str], **kw: Any) -> tuple[int, str]:
        if args[:3] == ['systemctl', 'start', failed_unit]:
            v.states[failed_unit] = 'failed'
            return 1, ''
        if args[:3] == ['systemctl', 'stop', failed_unit]:
            v.calls.append(args[1:])
            return 0, ''
        if args[:3] == ['systemctl', 'reset-failed', failed_unit] and reset in ('error', 'still-failed'):
            v.calls.append(args[1:])
            return (1 if reset == 'error' else 0), 'synthetic secret diagnostic'
        code, output = native(args, **kw)
        if (args[:3] == ['systemctl', 'show', adapters._HEADSCALE]
                and '--property=Id' in args and '--property=ControlGroup' in args
                and not v.path('/etc/systemd/system/' + adapters._HEADSCALE).exists()):
            # The retained not-found .service still exposes Service properties.
            # Only this final reset proof is varied, leaving prior B6 gates real.
            if reset.startswith('missing-'):
                key = reset.removeprefix('missing-')
                output = '\n'.join(line for line in output.splitlines() if not line.startswith(key + '='))
            elif reset.startswith('after-'):
                if v.states[failed_unit] == 'inactive':
                    key = 'Job' if reset == 'after-Job' else 'ActiveState'
                    output = output.replace(key + '=' + ('' if key == 'Job' else 'inactive'),
                                            key + '=' + ('42 start' if key == 'Job' else 'failed'))
            elif reset not in ('ok', 'error', 'still-failed'):
                values = dict(MainPID='42', ControlPID='42', ControlGroup='/live', Job='42 start',
                    Id='foreign.service', Names=adapters._HEADSCALE + ' foreign.service',
                    FragmentPath='/foreign.service', DropInPaths='/foreign.conf', NeedDaemonReload='yes',
                    LoadState='loaded', SubState='running')
                output = '\n'.join(reset + '=' + values[reset] if line.startswith(reset + '=') else line
                                   for line in output.splitlines())
        return code, output
    monkeypatch.setattr(v.io.manager, '_run', run)
    expected = v.lifecycle.capture('Enable', os.getuid())
    with pytest.raises(h.EnablePreparationRefused) as failure:
        v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480)
    assert failure.value.category == 'ready-restart-failed-turn-off'
    v.observers.close()
    v.states[failed_unit] = 'failed'
    expected = v.lifecycle.capture('Disable', os.getuid())
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
    calls = len(v.calls)
    result = v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected, revoke_succeeded=True)
    assert result == ({'outcome': 'off', 'residue': []} if reset == 'ok' else
                      {'outcome': 'partial_cleanup', 'residue': ['owned units: reset unconfirmed']})
    assert [call for call in v.calls[calls:] if call[0] == 'reset-failed'] == (
        [['reset-failed', failed_unit]] if reset in ('ok', 'error', 'still-failed', 'after-Job', 'after-active') else [])
    assert {name: (v.path('/etc/systemd/system/' + name).stat().st_ino,
                   v.path('/etc/systemd/system/' + name).read_bytes()) for name in UNITS} == units
    if reset != 'ok':
        assert v.receipts.current() is not None
        assert v.states[failed_unit] == ('inactive' if reset.startswith('after-') else 'failed')
        return
    assert v.io.manager.show_properties(failed_unit, ('ActiveState', 'SubState')) == dict(ActiveState='inactive', SubState='dead')
    assert v.io.inventory().detail == 'post-disable'
    assert v.lifecycle.setup_status(os.getuid()) == {'setup': 'off'}
    # Already-stranded shape stays read-only and named, never repaired by Status.
    v.states[failed_unit] = 'failed'
    status_calls = len(v.calls)
    from runtime.remote_access.helper_generation import host_state_category
    if failed_unit == adapters._HEADSCALE:
        # Immediate post-90ab9044 not-found/failed is still read as Off;
        # it has no receipt-bound Disable/reset admission. The later native
        # error-load/account/CA shape needs separate recovery authority too.
        assert v.lifecycle.setup_status(os.getuid()) == {'setup': 'off'}
        from runtime.remote_access.helper_generation import GenerationUnavailable
        with pytest.raises(GenerationUnavailable) as unavailable:
            v.lifecycle.capture('Disable', os.getuid())
        assert unavailable.value.category == 'not_applicable'
    else:
        try:
            v.lifecycle.setup_status(os.getuid())
        except Exception as error:
            assert host_state_category(error) == 'inventory'
        else:
            pytest.fail('stranded failed unit must not report off')
    assert v.states[failed_unit] == 'failed'
    assert not any(call[0] == 'reset-failed' for call in v.calls[status_calls:])
    v.states[failed_unit] = 'inactive'
    monkeypatch.setattr(v.io.manager, '_run', native)
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    assert len(v.mints) == 2


@pytest.fixture
def ufw_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Real stock UFW IPv4 files; redirect only the two fixed production reads."""
    paths = {}
    for name in ('before.rules', 'after.rules'):
        path = tmp_path / name
        path.write_bytes((Path(__file__).parent / 'fixtures' / 'ufw' / name).read_bytes())
        paths[name] = path
    native_open = os.open
    def open_rules(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        fixed = {'/etc/ufw/' + name: fixture for name, fixture in paths.items()}
        return native_open(fixed.get(str(path), path), flags, *args, **kwargs)
    monkeypatch.setattr(os, 'open', open_rules)
    return paths


@pytest.mark.parametrize('case,output,state', [
    ('deny-no-rule', '', 'likely_blocked'),
    ('both', '28443/tcp  ALLOW IN  Anywhere\n23478/udp  ALLOW IN  Anywhere\n', 'clear'),
    ('tcp-only', '28443/tcp  ALLOW IN  Anywhere\n', 'unverified'),
    ('udp-only', '23478/udp  ALLOW IN  Anywhere\n', 'unverified'),
    ('lan', '28443/tcp  ALLOW IN  192.168.1.0/24\n23478/udp  ALLOW IN  192.168.1.0/24\n', 'clear'),
    ('dial-ip-lan', '192.168.1.40 28443/tcp  ALLOW IN  192.168.1.0/24 # happyranch-home-headscale\n192.168.1.40 23478/udp  ALLOW IN  192.168.1.0/24 # happyranch-home-headscale\n', 'clear'),
    ('dial-ip-manual', '192.168.1.40 28443/tcp  ALLOW IN  192.168.1.0/24\n192.168.1.40 23478/udp  ALLOW IN  192.168.1.0/24\n', 'clear'),
    ('dial-ip-management', '22/tcp on enp0s2  ALLOW IN  Anywhere # management\n192.168.1.40 65000/tcp  ALLOW IN  192.168.1.0/24 # unrelated\n192.168.1.40 28443/tcp  ALLOW IN  192.168.1.0/24 # happyranch-home-headscale\n192.168.1.40 23478/udp  ALLOW IN  192.168.1.0/24 # happyranch-home-headscale\n22/tcp (v6) on enp0s2  ALLOW IN  Anywhere (v6)\n', 'clear'),
    ('home-interface', '28443/tcp on enp0s2  ALLOW IN  Anywhere\n23478/udp  ALLOW IN  Anywhere\n', 'unverified'),
    ('other-ip-lan', '192.168.1.41 28443/tcp  ALLOW IN  192.168.1.0/24\n192.168.1.41 23478/udp  ALLOW IN  192.168.1.0/24\n', 'unverified'),
    ('inactive', 'Status: inactive\n', 'clear'),
    ('unparsable', 'unrecognized synthetic output\n', 'unverified'),
    ('profile', 'OpenSSH  ALLOW IN  Anywhere\n', 'unverified'),
    ('v6-only', '28443/tcp (v6)  ALLOW IN  Anywhere (v6)\n23478/udp (v6)  ALLOW IN  Anywhere (v6)\n', 'likely_blocked'),
    ('allow-default', 'Default: allow (incoming), allow (outgoing), deny (routed)\n', 'unverified'),
    ('range', '23000:29000  ALLOW IN  192.168.1.0/24\n', 'clear'),
    ('limit', '28443/tcp  LIMIT IN  Anywhere\n23478/udp  ALLOW IN  Anywhere\n', 'unverified'),
    ('reject', 'Default: reject (incoming), allow (outgoing), deny (routed)\n', 'unverified'),
])
def test_thr327_firewall_read_only_child(composition: Any, ufw_rules: dict[str, Path], monkeypatch: pytest.MonkeyPatch,
                                       case: str, output: str, state: str) -> None:
    # dial-ip-{lan,manual,management}, other-ip-lan and home-interface observe
    # the real fixed child's advice/ports and unchanged inventory/services.
    # Regression: reject UFW's exact destination formatter or accept a different
    # IP/interface as evidence for this home. Prior LAN rows had no destination
    # IP or unrelated management interface. No test-only production seam.
    # All rows observe the fixed child argv/env and advice with zero effects.
    # Dropping PATH breaks distro UFW's sysctl lookup (MEM-993 D1). Parser-only
    # tests do not observe this process boundary; F3 uses a different worker.
    # This existing test needs no test-only production seam.
    import subprocess
    v = composition
    if case.startswith('dial-ip-') or case == 'other-ip-lan':
        # A real protected READY receipt supplies the destination; unrelated
        # addresses and unknown destination syntax must remain unverified.
        expected = v.lifecycle.capture('Enable', os.getuid())
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                    deadline=time.monotonic() + 480)['outcome'] == 'ready'
    prefix = 'Status: active\nLogging: on (low)\nDefault: deny (incoming), allow (outgoing), deny (routed)\nNew profiles: skip\n'
    if case in ('inactive', 'unparsable'):
        raw = output
    elif case in ('allow-default', 'reject'):
        raw = 'Status: active\n' + output
    else:
        raw = prefix + ('\nTo                         Action      From\n--                         ------      ----\n' + output if output else '')
    calls = []
    def run(argv: tuple, **kwargs: Any) -> Any:
        calls.append(argv)
        assert kwargs['env'] == {'LC_ALL': 'C', 'LANG': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'}
        assert 0 < kwargs['timeout'] <= 2
        return SimpleNamespace(returncode=0, stdout=raw.encode())
    monkeypatch.setattr(subprocess, 'run', run)
    before, services = staged_inventory(v.fixture), list(v.calls)
    result = v.lifecycle.dispatch('Enable', os.getuid(), 'firewall', None, deadline=time.monotonic() + 10)
    assert result == ({'firewall': state, 'ports': {'28443/tcp': 'skipped_ufw_absent',
                                                 '23478/udp': 'skipped_ufw_absent'}}
                      if case.startswith('dial-ip-') or case == 'other-ip-lan' else {'firewall': state})
    assert calls == [('/usr/sbin/ufw', 'status', 'verbose')]
    assert staged_inventory(v.fixture) == before and v.calls == services
    assert '192.168' not in json.dumps(result)


def test_thr327_firewall_enable_reaches_ready(composition: Any, ufw_rules: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    v = composition
    expected = v.lifecycle.capture('Enable', os.getuid())
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=0,
        stdout=b'Status: active\nDefault: deny (incoming), allow (outgoing), deny (routed)\n'))
    result = v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected, deadline=time.monotonic() + 480)
    assert result == {'outcome': 'ready', 'residue': []}
    assert v.receipts.current().phase == 'ready' and len(v.mints) == 1


def legacy_port_publication(v: Any) -> None:
    """Synthetic previous release: independent old ports, real receipt custody."""
    publication = v.path('/var/lib/happyranch-remote-access/headscale-publication.json')
    record = json.loads(publication.read_bytes())
    activation_path = v.path(ACTIVATION_PATH)
    activation = json.loads(activation_path.read_bytes())
    for name in ('config.yaml', 'derp.yaml'):
        path = '/etc/happyranch/headscale/' + name
        data = v.path(path).read_bytes()
        for current, old in ((b'28443', b'8443'), (b'23478', b'3478'),
                             (b'29090', b'19090'), (b'29443', b'50443')):
            data = data.replace(current, old)
        v.path(path).write_bytes(data)
        record['files'][path] = hashlib.sha256(data).hexdigest()
        activation['member_digests'][path] = record['files'][path]
    publication.write_bytes(json.dumps(record).encode())
    activation_path.write_bytes(json.dumps(activation).encode())
    sidecar = v.path('/etc/happyranch/sidecar.json')
    sidecar.write_bytes(sidecar.read_bytes().replace(b'control.happyranch.invalid:28443',
                                                   b'control.happyranch.invalid:8443'))
    # Old home_config and Headscale effects receipt the old bytes as well.
    transaction = v.path(TRANSACTION_PATH)
    txn = json.loads(transaction.read_bytes())
    for effect in txn['effects']:
        for path in effect['member_digests']:
            effect['member_digests'][path] = hashlib.sha256(v.path(path).read_bytes()).hexdigest()
    transaction.write_bytes(json.dumps(txn).encode())
    parsed = v.transactions.read_optional()
    assert parsed.matches(v.receipts.current())
    for effect in parsed.effects:
        assert dict(effect.member_digests) == {
            path: hashlib.sha256(v.path(path).read_bytes()).hexdigest() for path in effect.member_digests}
    role = json.loads(sidecar.read_bytes())['RoleIdentity']
    marker = hashlib.sha256((role + '\x00https://control.happyranch.invalid:8443').encode()).hexdigest()
    v.path('/var/lib/happyranch-tsnet-sidecar/credential.consumed').write_text(marker + '\n')


@pytest.mark.parametrize('method,step', [('Enable', 'enable'), ('Disable', 'stop')])
def test_thr327_old_ready_refuses_before_effects(composition: Any, method: str, step: str) -> None:
    v = composition
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    captured = v.lifecycle.capture(method, os.getuid())
    legacy_port_publication(v)
    before, calls = staged_inventory(v.fixture), list(v.calls)
    with pytest.raises(adapters.headscale_service.HeadscaleServiceError, match='publication-uncertain'):
        v.io._headscale_publication()
    for action in (lambda: v.lifecycle.capture(method, os.getuid()),
                   lambda: v.lifecycle.dispatch(method, os.getuid(), step, captured)):
        with pytest.raises(h.GenerationUnavailable) as refusal:
            action()
        assert refusal.value.category == 'turn_off_then_on'
        assert staged_inventory(v.fixture) == before and v.calls == calls


@pytest.mark.parametrize('tamper', ['', 'non-exact-url', 'tail', 'provision'])
def test_thr327_retained_legacy_sidecar_replaced_only(composition: Any, tamper: str) -> None:
    v = composition
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    old_ca = v.receipts.current().ca_der_sha256
    v.observers.close()
    v.observers = ExitStack()
    expected = v.lifecycle.capture('Disable', os.getuid())
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected,
                                revoke_succeeded=True)['outcome'] == 'off'
    # B6's old/new cleanup is byte-identical and does not rewrite the retained
    # sidecar. Its old URL is the only port-dependent residue (see source audit).
    sidecar = v.path('/etc/happyranch/sidecar.json')
    data = sidecar.read_bytes().replace(b'control.happyranch.invalid:28443', b'control.happyranch.invalid:8443')
    if tamper == 'non-exact-url':
        data = data.replace(b':8443"', b':8443/"')
    if tamper == 'tail':
        data = data.replace(b',"ControlURL"', b', "ControlURL"')
    sidecar.write_bytes(data)
    if tamper == 'provision':
        path = v.path('/etc/happyranch/provision.json')
        record = json.loads(path.read_bytes())
        record['digests']['sidecar.json'] = 'f' * 64
        path.write_bytes(json.dumps(record).encode())
    assert v.receipts.current() is None and v.transactions.read_optional() is None
    from runtime.remote_access.home_admission import HomeProfileAdmission, parse_live_pair
    before, calls = staged_inventory(v.fixture), list(v.calls)
    with pytest.raises(InstallerError, match='home control binding not provisioned'):
        parse_live_pair(v.io, {name: v.path('/etc/happyranch/' + name).read_bytes()
                              for name in ('connector.json', 'sidecar.json')})
    with pytest.raises(InstallerError):
        HomeProfileAdmission(v.io).require()  # retained data is never a trust binding
    assert staged_inventory(v.fixture) == before and v.calls == calls
    if tamper:
        with pytest.raises((InstallerError, ActivationRefused)):
            v.lifecycle.capture('Enable', os.getuid())
        assert staged_inventory(v.fixture) == before and v.calls == calls
        return
    v.admin.users, v.admin.nodes = (), ()
    v.head.ca_pem = ssl.DER_cert_to_PEM_cert(b'synthetic port-upgrade fresh CA').encode()
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert json.loads(expected)['prestate'] == 'post-disable'
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    assert json.loads(sidecar.read_bytes())['ControlURL'] == 'https://control.happyranch.invalid:28443'
    assert len(v.mints) == 2 and v.receipts.current().ca_der_sha256 != old_ca


@pytest.mark.parametrize('method', ['Enable', 'Disable'])
def test_thr327_old_ready_capture_refusal_frame(composition: Any, monkeypatch: pytest.MonkeyPatch,
                                                capsys: Any, method: str) -> None:
    v = composition
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    legacy_port_publication(v)
    monkeypatch.setattr(h, 'ManagedInstaller', lambda **kwargs: v.io)
    monkeypatch.setattr(sys, 'argv', ['home_activation_backend.py'])
    request = dict(method=method, uid=os.getuid(), step='capture', expected=None,
                   deadline=time.monotonic() + 30)
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode())))
    assert h.helper_main() == 1
    assert json.loads(capsys.readouterr().out) == {'refusal': 'turn_off_then_on'}


@pytest.fixture
def refresh_composition(composition: Any, monkeypatch: pytest.MonkeyPatch,
                        request: pytest.FixtureRequest) -> Iterator[Any]:
    """B13 extends the existing venue with config-loaded service state.

    Crypto, journals, issuer, pairing and private transport are real. Native
    process/port/TLS effects are simulated from separately loaded file bytes;
    no receipt supplies the serving oracle and no fixture performs rollback.
    """
    from copy import deepcopy
    from datetime import timedelta
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    from runtime.remote_access import helper_control, helper_invite_backend, invite_issuer, state_store
    from runtime.remote_access.authorization import TrustState
    from runtime.remote_access.identity import ConnectorIdentity
    from runtime.remote_access.invite_control import InviteControl
    from runtime.remote_access.home_refresh_fence import CeremonyFence
    from runtime.remote_access.pairing import PinnedPairingManager
    from runtime.remote_access.streams import StreamRegistry
    from runtime.remote_access.supervisor import _HelperOperations
    from scripts.test_invite_control import Peer
    from scripts.test_home_minter import setup as minter_setup
    import yaml
    v = composition
    boot = v.path('/proc/sys/kernel/random/boot_id')
    boot.parent.mkdir(parents=True, exist_ok=True)
    boot.write_text('11111111-1111-4111-8111-111111111111\n')
    from runtime.remote_access import home_address_refresh as refresh
    original_rollback = refresh.HomeAddressRefresh._rollback
    v.refresh_errors = []
    def diagnose(self: Any) -> None:
        error = sys.exc_info()[1]
        trace = None if error is None else error.__traceback__
        locations = []
        while trace is not None:
            locations.append((Path(trace.tb_frame.f_code.co_filename).name, trace.tb_lineno))
            trace = trace.tb_next
        v.refresh_errors.append((type(error).__name__, locations))
        original_rollback(self)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_rollback', diagnose)
    now = datetime.now(timezone.utc)
    options = getattr(request, 'param', {})
    ca_key = ed25519.Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Synthetic refresh CA')])
    ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key())
        .serial_number(1).not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(seconds=options.get('ca_remaining', 1000 * 86400)))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .sign(ca_key, None))
    v.head.ca_pem = ca.public_bytes(serialization.Encoding.PEM)
    def leaf(seconds: int = 365 * 86400) -> None:
        key = ed25519.Ed25519PrivateKey.generate()
        cert = (x509.CertificateBuilder().subject_name(x509.Name([])).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(hours=1))
            .not_valid_after(now + timedelta(seconds=seconds))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('control.happyranch.invalid')]), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, None))
        v.head.leaf_pem = cert.public_bytes(serialization.Encoding.PEM)
        v.head.leaf_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption())
    leaf(options.get('remaining', 365 * 86400))
    native_head = v.head.run
    v.renewals = []
    def materializer(args: list[str], **kw: Any) -> tuple[int, str]:
        if not args[0].endswith('happyranch-home-ca'):
            return native_head(args, **kw)
        if args[1] == 'renew-leaf':
            v.renewals.append(True)
            leaf()
            v.head.materializer_due = False
            # Native materializer's existing key-first atomicWrite contract.
            # Only its file effects are simulated; refresh owns all undo.
            staging = v.path('/var/lib/happyranch-remote-access/home-ca')
            parent = os.open(staging, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
                for name, data in (('leaf.key', v.head.leaf_key), ('leaf.pem', v.head.leaf_pem)):
                    pending = '.' + name + '.pending'
                    descriptor = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                         0o600, dir_fd=parent)
                    try:
                        os.fchown(descriptor, *v.io.root_owner)
                        os.fchmod(descriptor, 0o600)
                        with os.fdopen(descriptor, 'wb', closefd=False) as stream:
                            stream.write(data)
                            stream.flush()
                            os.fsync(descriptor)
                        os.replace(pending, name, src_dir_fd=parent, dst_dir_fd=parent)
                        os.fsync(parent)
                    finally:
                        os.close(descriptor)
            finally:
                os.close(parent)
            code, out = native_head([args[0], 'status'], **kw)
        else:
            code, out = native_head(args, **kw)
        status = json.loads(out)
        status['ca_not_after'] = ca.not_valid_after_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
        status['leaf_not_after'] = x509.load_pem_x509_certificate(v.head.leaf_pem).not_valid_after_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
        return code, json.dumps(status) + '\n'
    v.head.run = materializer
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
                                deadline=time.monotonic() + 480)['outcome'] == 'ready'
    v.head.materializer_due = options.get('due', False)
    v.initial = v.receipts.current()
    # Native persistent state is seeded independently of activation receipts.
    # Restarting a native process loads it; refresh must never replace it.
    v.path('/var/lib/happyranch-headscale/db.sqlite').write_bytes(b'synthetic existing native node database')
    put(v.path('/var/lib/happyranch-tsnet-sidecar/tailscaled.state'), json.dumps(dict(
        stable_id='self-stable', node_key_sha256='d' * 64, tailnet_addresses=['100.64.0.10'])).encode())
    v.admin.nodes = tuple(replace(node, node_key_sha256='d' * 64) for node in v.admin.nodes)
    v.native_authority = {path: v.path(path).read_bytes() for path in (
        '/var/lib/happyranch-headscale/db.sqlite', '/var/lib/happyranch-tsnet-sidecar/tailscaled.state',
        '/var/lib/happyranch-tsnet-sidecar/credential.consumed')}
    v.loaded = {}
    def load(name: str) -> None:
        if name == 'happyranch-headscale.service':
            v.loaded['headscale'] = yaml.safe_load(v.path('/etc/happyranch/headscale/config.yaml').read_bytes())
            v.loaded['cert'] = v.path('/etc/happyranch/headscale/server.crt').read_bytes()
            v.loaded['key'] = v.path('/etc/happyranch/headscale/server.key').read_bytes()
        if name == 'happyranch-tsnet-sidecar.service':
            v.loaded['sidecar'] = json.loads(v.path('/etc/happyranch/sidecar.json').read_bytes())
    for unit in ('happyranch-headscale.service', 'happyranch-tsnet-sidecar.service'):
        load(unit)
    v.loaded_observation = lambda: dict(format='observe-self@1',
        **json.loads(v.path('/var/lib/happyranch-tsnet-sidecar/tailscaled.state').read_bytes()),
        control_url='https://control.happyranch.invalid:28443',
        binding=deepcopy(v.loaded['sidecar']['home_binding']))
    native_run = v.io._run
    def systemd(args: list[str], **kw: Any) -> tuple[int, str]:
        if args[:3] == ['systemctl', 'start', 'happyranch-headscale.service']:
            if not v.path('/var/lib/happyranch-headscale/db.sqlite').exists():
                result = native_run(args, **kw)
                load(args[2])
                return result
            assert_locked(v)
            v.calls.append(args[1:])
            v.states[args[2]] = 'active'
            load(args[2])
            return 0, ''
        if args[:3] == ['systemctl', 'start', 'happyranch-managed.target']:
            if not v.path('/var/lib/happyranch-tsnet-sidecar/tailscaled.state').exists():
                v.path('/var/lib/happyranch-tsnet-sidecar').mkdir(mode=0o700, parents=True, exist_ok=True)
                put(v.path('/var/lib/happyranch-tsnet-sidecar/tailscaled.state'), json.dumps(dict(
                    stable_id='self-stable', node_key_sha256='c' * 64,
                    tailnet_addresses=['100.64.0.10'])).encode())
                load('happyranch-tsnet-sidecar.service')
                return native_run(args, **kw)
            # Re-serving the target loads its dependency configs. It neither
            # re-enrolls the existing node nor creates a second observer socket.
            assert_locked(v)
            v.calls.append(args[1:])
            for unit in ('happyranch-managed.target', 'happyranch-connector.service',
                         'happyranch-tsnet-sidecar.service', 'happyranch-release-verifier.socket'):
                v.states[unit] = 'active'
            load('happyranch-tsnet-sidecar.service')
            return 0, ''
        result = native_run(args, **kw)
        if args[0] == 'systemctl' and args[1] == 'start':
            load(args[2])
        return result
    v.io._run = systemd
    v.io.manager = SystemdServiceManager(system=True, run=systemd)
    from runtime.remote_access import headscale_service
    def ports(address: str, **kw: Any) -> None:
        assert v.loaded['headscale']['listen_addr'] == address + ':28443'
    monkeypatch.setattr(headscale_service, 'require_owned_ports', ports)
    create, wrap = socket.create_connection, ssl.SSLContext.wrap_socket
    class Wire:
        def __enter__(self) -> Any: return self
        def __exit__(self, *args: Any) -> None: pass
        def getpeercert(self, **kw: Any) -> bytes:
            return ssl.PEM_cert_to_DER_cert(v.loaded['cert'].decode())
    def connect(address: Any, **kw: Any) -> Any:
        if isinstance(address, tuple) and address[1] == 28443:
            ports(address[0])
            return Wire()
        return create(address, **kw)
    def tls(self: Any, connection: Any, **kw: Any) -> Any:
        if isinstance(connection, Wire):
            assert kw['server_hostname'] == 'control.happyranch.invalid'
            return connection
        return wrap(self, connection, **kw)
    monkeypatch.setattr(socket, 'create_connection', connect)
    monkeypatch.setattr(ssl.SSLContext, 'wrap_socket', tls)
    # Simulated root admission above and actual test-owned protected file
    # custody below are separate native seams, as in the existing owner venue.
    for module in (invite_issuer, state_store, helper_control):
        monkeypatch.setattr(module, 'os', SimpleNamespace(**(dict(vars(os)) | {'geteuid': os.getuid})))
    connector = json.loads(v.path('/etc/happyranch/connector.json').read_bytes())
    identity = ConnectorIdentity(**{k: connector[k] for k in ('tenant_id', 'home_id', 'connector_id')})
    v.trust = state_store.AtomicFileTrustStateStore(v.path('/var/lib/happyranch-connector/trust-state.json'),
                                                  TrustState(identity, 0, 0))
    v.fence = CeremonyFence(root=v.root, root_owner=v.io.root_owner)
    v.manager = PinnedPairingManager(state_store=v.trust, identity=identity, registry=StreamRegistry(),
                                     ceremony_admission=v.fence.require_open)
    class Operations:
        def mutation_lock(self) -> Any: return v.manager.mutation_lock()
        def status(self) -> Any:
            return helper_control.Snapshot(v.trust.snapshot()[1], os.getuid(), True, 'ready', True, None, ())
        def reserve_invite(self, *a: Any, **kw: Any) -> int: return InviteControl(v.manager).reserve_invite(*a, **kw)
        def invalidate_invite(self, *a: Any, **kw: Any) -> int: return InviteControl(v.manager).invalidate_invite(*a, **kw)
        def revoke_all(self, *a: Any, **kw: Any) -> int: return InviteControl(v.manager).revoke_all(*a, **kw)
        def refresh_fence(self, *args: Any, **kw: Any) -> None:
            _HelperOperations(SimpleNamespace(_home_ceremony_fence=v.fence)).refresh_fence(*args, **kw)
    with __import__('tempfile').TemporaryDirectory(prefix='hr-refresh-', dir='/tmp') as directory:
        control_path = str(Path(directory) / 'control.sock')
        monkeypatch.setattr(helper_control, 'CONTROL_SOCKET', control_path)
        client_type = helper_control.ControlClient
        def listen() -> None:
            listener = helper_control.ControlListener(Operations())
            v.refresh_listener = listener
            handle = listener.handler.handle
            monkeypatch.setattr(listener.handler, 'handle', lambda connection: handle(Peer(connection, [])))
            client = client_type(control_path)
            monkeypatch.setattr(helper_control, 'ControlClient', lambda: client)
            monkeypatch.setattr(helper_invite_backend, 'ControlClient', lambda: client)
        listen()
        locked, admin, records, clock, events = minter_setup()
        locked._user = 'happyranch-invite'
        clock.now = now
        @contextmanager
        def lock() -> Iterator[Any]: yield locked
        monkeypatch.setattr(helper_invite_backend.home_admin, '_locked', lock)
        v.invites = helper_invite_backend.HelperInviteBackend(v.io)
        v.invite_clock, v.invite_events, v.invite_admin = clock, events, admin
        v.invite_records = records
        v.refresh_call = lambda: v.lifecycle.dispatch('RefreshHomeAddress', os.getuid(), 'refresh',
            v.lifecycle.capture('RefreshHomeAddress', os.getuid()), deadline=time.monotonic() + 480,
            before_commit=lambda: None)
        def reconstruct() -> None:
            """Drop every Python owner/listener, retaining only native effects/files."""
            v.refresh_listener.close()
            v.observers.close()
            old_io = v.io
            v.io = type(old_io)(root=v.root, root_owner=old_io.root_owner, layout=old_io.layout,
                run=systemd, lookup_user=old_io._lookup_user, lookup_group=old_io._lookup_group)
            v.receipts = HomeActivationStore(root=v.root, root_owner=v.io.root_owner)
            v.transactions = HomeActivationTransactionStore(root=v.root, root_owner=v.io.root_owner)
            v.lifecycle = h.HelperLifecycleBackend(v.io)
            v.trust = state_store.AtomicFileTrustStateStore(v.trust._path, TrustState(identity, 0, 0))
            v.fence = CeremonyFence(root=v.root, root_owner=v.io.root_owner)
            v.manager = PinnedPairingManager(state_store=v.trust, identity=identity, registry=StreamRegistry(),
                ceremony_admission=v.fence.require_open, now_fn=v.invite_clock)
            v.invites = helper_invite_backend.HelperInviteBackend(v.io)
            v.observers = ExitStack()
            v.observers.enter_context(observations(v))
            listen()
        v.reconstruct = reconstruct
        v.head.dial_ip = '192.168.1.41'
        try:
            yield v
        finally:
            v.refresh_listener.close()


@pytest.mark.parametrize('phase', ['issued', 'pending', 'delivery'])
@pytest.mark.parametrize('failure', ['none', 'recheck', 'lost-cancel-reply'])
def test_refresh_cancels_ceremony_without_changing_grants(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, phase: str, failure: str) -> None:
    """B10 cancellation survives address commit/undo; grants and rate fences do.

    Regression: skip cancellation or apply the ceremony fence to approved HTTP.
    B11's phase table has no address publication; pinned HTTP keepers have no
    refresh fence. The generation table starts with no invite. No production seam.
    """
    from copy import deepcopy
    from datetime import timedelta
    from runtime.remote_access import helper_control, home_address_refresh as refresh
    from runtime.remote_access.invite_v2 import decode
    from runtime.remote_access.pairing import PairingError
    from runtime.remote_access.authorization import PendingPairing
    from runtime.remote_access.streams import StreamRegistry
    from scripts.test_invite_control import Peer
    v = refresh_composition
    rollback = failure != 'none'
    now = v.invite_clock()
    control = v.initial.control_plane_id
    v.manager.issue_invite_record(hashlib.sha256(b'synthetic-approved').hexdigest(), now + timedelta(seconds=240))
    approved = v.manager.redeem('synthetic-approved', 'approved-node', control, now)
    assert approved is not None
    device = v.manager.approve_pending(approved.generation, (control, 'approved-node'))
    credential = v.manager.complete(approved.completion_handle, 'approved-node', control, now)
    assert device is not None and credential is not None
    # Shipping HRID listener/context/gateway, with only the final daemon hop
    # simulated. The exact manager/store/registry also own the refresh ceremony.
    from runtime.remote_access import managed_provider as managed
    from runtime.remote_access.credentials import StaticDaemonCredentialProvider
    from runtime.remote_access.forwarding import ForwardingHarness
    from scripts.test_managed_admission import READY, call, policy_now, result as http_result
    import tempfile
    scratch = tempfile.TemporaryDirectory(prefix='hr-refresh-http-', dir='/tmp')
    request.addfinalizer(scratch.cleanup)
    socket_path = Path(scratch.name) / 'ingress.sock'
    monkeypatch.setattr(managed, 'INGRESS_SOCKET', socket_path)
    monkeypatch.setattr(managed, 'os', SimpleNamespace(**(dict(vars(os)) | {'geteuid': os.getuid})))
    monkeypatch.setattr(managed.pwd, 'getpwnam', lambda name: SimpleNamespace(pw_uid=os.getuid()))
    forwarder = ForwardingHarness()
    def serving() -> Any:
        context = managed.make_pinned_context_factory(identity=v.trust.load().connector_identity,
            pairing=v.manager, control_plane_id=control, policy=policy_now(),
            credential_provider=StaticDaemonCredentialProvider('synthetic-refresh-daemon-bearer'),
            forwarder=forwarder, registry=v.manager._registry)
        adapter = managed.ManagedProviderAdapter(config=managed.ManagedProviderConfig(
            profile=managed.LINUX_IDENTITY_PROFILE, control_plane_id=control), readiness=READY,
            pairing=v.manager, identity=v.trust.load().connector_identity, ctx_factory=context)
        adapter.start()
        request.addfinalizer(adapter.stop)
        return adapter
    provider = serving()
    def protected() -> None:
        forwarded = len(forwarder.streams)
        assert http_result(call(socket_path, 'approved-node', credential=credential))[0] == 200
        assert len(forwarder.streams) == forwarded + 1
        assert http_result(call(socket_path, 'wrong-node', credential=credential))[0] == 403
        assert len(forwarder.streams) == forwarded + 1, 'wrong HRID reached the daemon hop'
    protected()
    with v.trust.transaction() as tx:
        for consumed in (False, True):
            tx.state.pending_pairings['unrelated-' + str(consumed)] = PendingPairing(
                hashlib.sha256(('synthetic-unrelated-' + str(consumed)).encode()).hexdigest(),
                now + timedelta(seconds=240), consumed)
    def issue() -> dict:
        return v.invites.dispatch('IssueInvite', os.getuid(), 'issue', v.invites.capture(os.getuid()),
            deadline=time.monotonic() + 60, before_commit=lambda: None)
    old = issue()
    assert old['result'] == 'complete'
    parsed = decode(old['invite'], now=int(now.timestamp()))
    assert parsed.dial_ip == '192.168.1.40'
    # Capture the approved saved client BEFORE cancellation/publication. The
    # native peer supplies the SAME grant/node already approved by this host.
    import importlib.util
    import unittest
    spec = importlib.util.spec_from_file_location('refresh_linux_client_keeper',
        Path(__file__).resolve().parents[1] / 'packaging/linux/desktop/test_client.py')
    linux = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(linux)
    # The host fixture simulates root globally; the client's private runtime
    # directory belongs to the real test user, as in its standalone venue.
    monkeypatch.setattr(linux.client, 'os', SimpleNamespace(**(dict(vars(os)) | {'geteuid': os.getuid})))
    saved_client = linux.ClientTests('test_address_recovery_frame_identity_and_grant')
    request.addfinalizer(saved_client.doCleanups)
    saved_client.setUp()
    saved_client.invite = linux.client._codec.DecodedInvite(**{
        name: getattr(parsed, name) for name in parsed.__slots__})
    (saved_client.prefix / 'stable-node').write_text('approved-node')
    (saved_client.prefix / 'saved-credential').write_text(credential)
    saved_client.session.join(saved_client.invite, save_intent=True)
    saved_client.session.pair()
    assert not saved_client.session.complete()
    assert saved_client.session.complete()
    saved_record = saved_client.session.saved_record()
    saved_client.session.stop()
    saved_client.environment.stop()
    pending = None
    if phase != 'issued':
        pending = v.manager.redeem(parsed.pair_secret, 'old-node', control, now)
        assert pending is not None
    if phase == 'delivery':
        assert v.manager.approve_pending(pending.generation, (control, 'old-node')) is not None
        assert v.trust.load().delivery is not None
    journal = v.path('/var/lib/happyranch-remote-access/home-issuer/invite-issuer.json')
    before = json.loads(journal.read_bytes())
    trust = deepcopy(v.trust.load())
    consumed = v.path('/var/lib/happyranch-tsnet-sidecar/credential.consumed').read_bytes()
    creation_windows = deepcopy(v.invite_records.windows)
    quiesce, verify = refresh.HomeAddressRefresh._quiesce, refresh.HomeAddressRefresh._verify
    closed = []
    def denied() -> None:
        assert v.manager.redeem(parsed.pair_secret, 'old-node', control, now) is None
        if pending is not None:
            assert v.manager.approve_pending(pending.generation, (control, 'old-node')) is None
            assert v.manager.complete(pending.completion_handle, 'old-node', control, now) is None
        assert v.manager.admit(credential, 'approved-node', control, now).ok
        assert http_result(call(socket_path, 'old-node', '/pair/invite', body=parsed.pair_secret.encode()))[0] == 403
        if pending is not None:
            assert http_result(call(socket_path, 'old-node', '/pair/complete',
                body=pending.completion_handle.encode()))[0] == 403
        protected()
    def while_closed(self: Any) -> None:
        assert v.fence.read()['state'] == 'closed'
        assert json.loads(journal.read_bytes()) == before | {'outcome': 'recovered'}
        denied()
        assert issue() == {'result': 'refused'}
        with pytest.raises(PairingError):
            v.manager.issue_invite_record('f' * 64, now + timedelta(seconds=240))
        closed.append(True)
        quiesce(self)
    def recheck(self: Any, receipt: Any, *, old: bool) -> None:
        verify(self, receipt, old=old)
        if rollback and not old:
            raise OSError('synthetic recheck after invite cancellation')
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_quiesce', while_closed)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', recheck)
    if failure == 'lost-cancel-reply':
        lost = []
        class LostReply(Peer):
            def sendall(self, raw: bytes) -> None:
                if (not lost and b'"result":"ok"' in raw and self.frames
                        and json.loads(self.frames[0])['method'] == 'invite-invalidate@1'):
                    self.frames.append(raw)
                    lost.append(True)
                    raise OSError('synthetic dropped B10 cancellation reply')
                super().sendall(raw)
        monkeypatch.setattr(v.refresh_listener.handler, 'handle', lambda connection:
            helper_control.ControlHandler.handle(v.refresh_listener.handler, LostReply(connection, [])))
        baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
        assert v.refresh_call() == {'outcome': 'uncertain'}
        assert lost and not closed and v.fence.read()['state'] == 'closed'
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        assert json.loads(journal.read_bytes()) == before | {'outcome': 'uncertain'}
        denied()
        recovered = v.invites.dispatch('RecoverInvite', os.getuid(), 'recover', v.invites.capture(os.getuid()),
            deadline=time.monotonic() + 60, before_commit=lambda: None)
        assert recovered == dict(outcome='complete', invite='recovered', cleanup='complete')
    result = v.refresh_call()
    assert json.loads(journal.read_bytes()) == before | {'outcome': 'recovered'}
    assert result == {'outcome': 'rolled_back' if rollback else 'complete'}, v.refresh_errors
    assert closed and v.fence.read()['state'] == 'open'
    after = v.trust.load()
    expected_devices = dict(trust.devices)
    if phase == 'delivery':
        expected_devices[trust.delivery.device_id] = replace(expected_devices[trust.delivery.device_id],
            revoked=True)
    assert after.devices == expected_devices
    assert after.revocation_epoch == (trust.pairing_epoch + 1 if phase == 'delivery' else trust.revocation_epoch)
    for field in ('connector_identity', 'pairing_epoch', 'current_device_id', 'pending_pairings'):
        assert getattr(after, field) == getattr(trust, field)
    assert after.invite_record is after.pending_approval is after.delivery is None
    assert v.path('/var/lib/happyranch-tsnet-sidecar/credential.consumed').read_bytes() == consumed
    assert v.invite_records.windows == creation_windows
    denied()
    v.invite_clock.now = datetime.fromtimestamp(before['not_before'], timezone.utc) - timedelta(microseconds=1)
    assert issue() == {'result': 'rate_limited'}
    assert json.loads(journal.read_bytes()) == before | {'outcome': 'recovered'}
    # Recreate the serving owner with a real protected-store reload. Advance
    # only existing fixture clocks, keeping the private protocol's wall clock
    # and the pairing owner's five-minute bound consistent without sleeping.
    v.invite_clock.now = datetime.fromtimestamp(before['not_before'], timezone.utc)
    wall = time.time
    elapsed = (v.invite_clock() - now).total_seconds()
    monkeypatch.setattr(helper_control.time, 'time', lambda: wall() + elapsed)
    from runtime.remote_access.state_store import AtomicFileTrustStateStore
    v.trust = AtomicFileTrustStateStore(v.trust._path, after)
    v.manager = type(v.manager)(state_store=v.trust, identity=trust.connector_identity,
        registry=StreamRegistry(), ceremony_admission=v.fence.require_open, now_fn=v.invite_clock)
    v.invites = type(v.invites)(v.io)
    provider.stop()
    provider = serving()
    denied()
    new = issue()
    assert new['result'] == 'complete'
    details = decode(new['invite'], now=int(v.invite_clock().timestamp()))
    assert details.dial_ip == ('192.168.1.40' if rollback else '192.168.1.41')
    assert details.home_endpoint == v.initial.home_endpoint
    assert (details.home_id, details.control_plane_id, details.connector_id) == (
        parsed.home_id, parsed.control_plane_id, parsed.connector_id)
    assert details.ca_der == parsed.ca_der and details.pair_secret != parsed.pair_secret
    if phase == 'issued' and failure == 'none':
        # C13/C15: production-issued synthetic bytes traverse the existing GTK
        # explicit Copy keeper. Carry bytes via stdin only, never logs/files/argv.
        source = Path(__file__).resolve().parents[1]
        script = """import json,sys,unittest
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'packaging/linux/desktop'))
from test_client_gtk import GTKTests
case=GTKTests('test_host_invite_sheet_copy_expiry_and_close')
value=json.load(sys.stdin)
case.refresh_issue=(value['invite'],value['expires_at'])
result=unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite([case]))
if result.skipped: print('C13_COPY_NOT_RUN: GTK desktop unavailable')
raise SystemExit(0 if result.wasSuccessful() else 1)
"""
        copied = subprocess.run(['/usr/bin/python3', '-B', '-c', script], cwd=source,
            input=json.dumps(new).encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, 'GSETTINGS_BACKEND': 'memory'}, timeout=30, check=False)
        assert copied.returncode == 0, copied.stderr.decode(errors='replace')[-2000:]
        print(copied.stdout.decode(errors='replace').strip() or 'C13 actual IssueInvite -> GTK Copy keeper passed')
        assert details.control_url == 'https://control.happyranch.invalid:28443'

    # R5-Linux-C19: drive the existing saved-client keeper with these actual
    # produced host details and the same approved native node/grant. Native
    # HRP1 remains the harmless executable peer; no real network is changed.
    keeper = linux.ClientTests('test_address_recovery_frame_identity_and_grant')
    keeper.host_refresh = (parsed, details, 'approved-node', credential, saved_record)
    outcome = unittest.TestResult()
    keeper.run(outcome)
    assert outcome.testsRun == 1 and outcome.wasSuccessful(), (outcome.errors, outcome.failures)
    assert v.manager.redeem(details.pair_secret, 'new-node', control, v.invite_clock()) is not None
    assert v.trust.load().devices == expected_devices


@pytest.mark.parametrize('failure', ['none', 'recheck'])
def test_refresh_serializes_redemption_before_trust_commit(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """R6d: an already-admitted redemption cannot survive refresh cancellation.

    The issuer race stops before delivery; the ceremony table redeems before
    refresh begins. Neither holds the actual trust commit across fence closure.
    Regression: omit B10 cancellation, allowing its pending handle after reopen.
    Only the existing trust/native seams are paused; no production test seam.
    """
    from copy import deepcopy
    from datetime import timedelta
    from runtime.remote_access import home_address_refresh as refresh, state_store
    from runtime.remote_access.invite_v2 import decode
    v = refresh_composition
    now, control = v.invite_clock(), v.initial.control_plane_id
    v.manager.issue_invite_record(hashlib.sha256(b'synthetic-existing-grant').hexdigest(), now + timedelta(seconds=240))
    approved = v.manager.redeem('synthetic-existing-grant', 'approved-node', control, now)
    assert approved is not None
    assert v.manager.approve_pending(approved.generation, (control, 'approved-node')) is not None
    credential = v.manager.complete(approved.completion_handle, 'approved-node', control, now)
    assert credential is not None
    issued = v.invites.dispatch('IssueInvite', os.getuid(), 'issue', v.invites.capture(os.getuid()),
        deadline=time.monotonic() + 60, before_commit=lambda: None)
    assert issued['result'] == 'complete'
    old = decode(issued['invite'], now=int(now.timestamp()))
    trust, native_nodes, windows = deepcopy(v.trust.load()), v.admin.nodes, deepcopy(v.invite_records.windows)
    baseline = {path: v.path(path).read_bytes() for path in refresh.MEMBERS}
    mints, calls = list(v.mints), list(v.calls)
    reached, release, closed = threading.Event(), threading.Event(), threading.Event()
    commit, fence, verify = state_store._TrustStateTransaction.commit, refresh.HomeAddressRefresh._fence, refresh.HomeAddressRefresh._verify
    errors, redeemed, results = [], [], []
    def committing(self: Any) -> None:
        pending = self.state.pending_approval
        if (self._store is v.trust and pending is not None and pending.stable_node_id == 'racing-node'
                and not self._published and not reached.is_set()):
            reached.set()
            assert release.wait(5), 'test-owned redemption was not released'
        commit(self)
    def fencing(self: Any, *, opening: bool, receipt: Any) -> None:
        fence(self, opening=opening, receipt=receipt)
        if not opening:
            closed.set()
    def checking(self: Any, receipt: Any, *, old: bool) -> None:
        verify(self, receipt, old=old)
        if failure == 'recheck' and not old:
            raise OSError('synthetic post-redemption verification failure')
    def run(operation: Any, output: list) -> None:
        try:
            output.append(operation())
        except BaseException as error:
            errors.append(error)
    monkeypatch.setattr(state_store._TrustStateTransaction, 'commit', committing)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_fence', fencing)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', checking)
    redemption = threading.Thread(target=run, args=(lambda: v.manager.redeem(
        old.pair_secret, 'racing-node', control, now), redeemed))
    worker = threading.Thread(target=run, args=(v.refresh_call, results))
    redemption.start()
    try:
        assert reached.wait(5), 'actual redemption trust commit not reached'
        worker.start()
        assert closed.wait(5), 'refresh did not reach durable fence closure'
        assert worker.is_alive() and not results
        assert v.fence.read()['state'] == 'closed'
        assert {path: v.path(path).read_bytes() for path in refresh.MEMBERS} == baseline
        assert v.calls == calls and v.mints == mints, 'refresh effects preceded redemption settlement'
    finally:
        release.set()
        redemption.join(5)
        if worker.ident is not None:
            worker.join(10)
        assert not redemption.is_alive() and not worker.is_alive(), 'test-owned operations did not settle'
    assert not errors and len(redeemed) == 1 and redeemed[0] is not None
    pending = redeemed[0]
    assert results == [{'outcome': 'rolled_back' if failure == 'recheck' else 'complete'}], v.refresh_errors
    assert v.fence.read()['state'] == 'open'
    assert v.trust.load().pending_approval is None, 'racing redemption survived B10 cancellation'
    operation = refresh.read_record(v.io)['operation_id']
    # Reconstruct the private listener and every serving/persistence owner,
    # independently retaining the native node, key, loaded state and DB.
    owners = (v.io, v.lifecycle, v.trust, v.manager, v.fence, v.invites, v.refresh_listener)
    v.reconstruct()
    assert all(before is not after for before, after in zip(owners,
        (v.io, v.lifecycle, v.trust, v.manager, v.fence, v.invites, v.refresh_listener)))
    assert refresh.read_record(v.io)['operation_id'] == operation
    assert v.manager.redeem(old.pair_secret, 'racing-node', control, now) is None
    assert v.manager.approve_pending(pending.generation, (control, 'racing-node')) is None
    assert v.manager.complete(pending.completion_handle, 'racing-node', control, now) is None
    assert v.manager.admit(credential, 'approved-node', control, now).ok
    current = v.receipts.current()
    assert (current.dial_ip, current.activation_generation) == (
        ('192.168.1.40', 0) if failure == 'recheck' else ('192.168.1.41', 1))
    assert current.home_endpoint == v.initial.home_endpoint and current.ca_der_sha256 == v.initial.ca_der_sha256
    after = v.trust.load()
    for field in ('devices', 'connector_identity', 'current_device_id', 'pending_pairings', 'pairing_epoch', 'revocation_epoch'):
        assert getattr(after, field) == getattr(trust, field)
    assert v.invite_records.windows == windows and v.admin.nodes == native_nodes and v.mints == mints
    assert {path: v.path(path).read_bytes() for path in v.native_authority} == v.native_authority


@pytest.mark.parametrize('boundary', ['before-reserve', 'after-reserve', 'before-delivery'])
def test_refresh_serializes_inflight_issuer_and_fences_delivery(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, boundary: str) -> None:
    """R6d: refuse unfinished mints; fence issued text before private delivery.

    Removing _begin's minting guard or _issue's final live check violates these
    boundaries. The phase table above starts after issuer custody releases.
    No production test seam; native/process simulations match the existing venue.
    """
    from runtime.remote_access import helper_control, home_address_refresh as refresh
    from runtime.remote_access.invite_issuer import HomeInviteIssuer
    from runtime.remote_access.invite_v2 import decode
    v = refresh_composition
    reached, release = threading.Event(), threading.Event()
    client_type = type(helper_control.ControlClient())
    reserve, write = client_type.reserve_invite, HomeInviteIssuer._write
    def pause() -> None:
        reached.set()
        assert release.wait(5), 'test-owned issuer pause was not released'
    def reserved(self: Any, *args: Any, **kwargs: Any) -> int:
        if not reached.is_set() and boundary == 'before-reserve':
            pause()
        result = reserve(self, *args, **kwargs)
        if not reached.is_set() and boundary == 'after-reserve':
            pause()
        return result
    def written(self: Any, parent: int, record: dict) -> None:
        write(self, parent, record)
        if boundary == 'before-delivery' and record['outcome'] == 'issued' and not reached.is_set():
            pause()
    monkeypatch.setattr(client_type, 'reserve_invite', reserved)
    monkeypatch.setattr(HomeInviteIssuer, '_write', written)
    results, errors = [], []
    def issue() -> None:
        try:
            results.append(v.invites.dispatch('IssueInvite', os.getuid(), 'issue', v.invites.capture(os.getuid()),
                deadline=time.monotonic() + 60, before_commit=lambda: None))
        except BaseException as error:
            errors.append(type(error).__name__)
    worker = threading.Thread(target=issue)
    protected = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    calls, mints = list(v.calls), list(v.mints)
    worker.start()
    try:
        assert reached.wait(3), 'real issuer did not reach the selected boundary'
        journal = v.path('/var/lib/happyranch-remote-access/home-issuer/invite-issuer.json')
        selected = json.loads(journal.read_bytes())
        assert selected['outcome'] == ('issued' if boundary == 'before-delivery' else 'minting')
        if boundary == 'before-delivery':
            assert v.refresh_call() == {'outcome': 'uncertain'}
            assert v.path(refresh.PATH).exists() and v.fence.read()['state'] == 'closed'
        else:
            with pytest.raises(refresh.RefreshRefused):
                v.refresh_call()
            assert not v.path(refresh.PATH).exists() and v.fence.read() is None
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == protected
        assert v.calls == calls and v.mints == mints
        assert json.loads(journal.read_bytes()) == selected
    finally:
        release.set()
        worker.join(5)
        assert not worker.is_alive(), 'test-owned issuer did not settle'
    assert not errors and len(results) == 1
    issued = json.loads(journal.read_bytes())
    assert issued['operation_id'] == selected['operation_id']
    if boundary == 'before-delivery':
        assert results[0]['result'] == 'uncertain', 'closed admission delivered an old-address invite'
        assert set(results[0]) == {'result'}
        assert issued == selected and v.fence.read()['state'] == 'closed'
        recovered = v.invites.dispatch('RecoverInvite', os.getuid(), 'recover', v.invites.capture(os.getuid()),
            deadline=time.monotonic() + 60, before_commit=lambda: None)
        assert recovered == dict(outcome='complete', invite='recovered', cleanup='complete')
        assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
        assert v.trust.load().invite_record is v.trust.load().pending_approval is v.trust.load().delivery is None
        assert json.loads(journal.read_bytes()) == issued | {'outcome': 'recovered'}
        assert v.receipts.current() == v.initial and v.fence.read()['state'] == 'open'
        return
    assert results[0]['result'] == 'complete'
    old = decode(results[0]['invite'], now=int(v.invite_clock().timestamp()))
    assert v.refresh_call() == {'outcome': 'complete'}, v.refresh_errors
    assert json.loads(journal.read_bytes()) == issued | {'outcome': 'recovered'}
    assert v.manager.redeem(old.pair_secret, 'racing-node', v.initial.control_plane_id, v.invite_clock()) is None
    assert v.receipts.current().dial_ip == '192.168.1.41' and v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('firewall,failure', [('absent', 'none'), ('absent', 'recheck')] + [
    (kind, fault) for kind in ('same-subnet', 'cross-subnet')
    for fault in ('none', 'recheck', 'lost-rule', 'collision', 'collision-untagged', 'collision-deny',
                  'inactive-owned', 'absent-owned')])
def test_refresh_complete_generation_and_stable_authority(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, firewall: str, failure: str) -> None:
    """R4/R5/R8: independent disk/loaded-state oracles, unchanged stable inputs.

    Regression: omit a publication/restart or old-rule removal, adopt a foreign
    new tuple, discard acquired ownership when UFW is unavailable, omit native
    rule recheck or renew on IP change. Existing Enable
    tests stop at first activation; the existing single-generation NativeUFW
    cases cannot observe a migration or its undo. No production test seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    fail_recheck = failure != 'none'
    native = None
    if firewall != 'absent':
        from copy import deepcopy
        from scripts.test_home_firewall import NativeUFW
        from runtime.remote_access import headscale_service
        from runtime.remote_access.home_headscale import LANInterface, LANDefaultRoute
        native = NativeUFW(v, monkeypatch)
        v.head.dial_ip = '192.168.1.40'
        monkeypatch.setattr(headscale_service, 'collect_lan_inventory', lambda: (
            (LANInterface(2, True, False, (v.head.dial_ip,), (24,)),),
            (LANDefaultRoute(2, v.head.dial_ip),)))
        backend = h.HomeActivationBackend(io=v.io)
        with backend._transactions.locked():
            backend._firewall().enable()
        v.head.dial_ip = '10.23.4.41' if firewall == 'cross-subnet' else '192.168.1.41'
        subnet = '10.23.4.0/24' if firewall == 'cross-subnet' else '192.168.1.0/24'
        native.bindings.add((subnet, v.head.dial_ip))
        foreign = native.rule(65000, 'tcp', comment='operator-managed')
        native.rules.append(foreign)
        if failure.startswith('collision'):
            native.rules.append(native.rule(28443, 'tcp', subnet=subnet, address=v.head.dial_ip,
                comment='' if failure == 'collision-untagged' else 'happyranch-home-headscale',
                action='deny' if failure == 'collision-deny' else 'allow'))
        foreign_before = deepcopy(vars(foreign))
        baseline_rules = deepcopy([vars(rule) for rule in native.rules])
    if failure in ('recheck', 'lost-rule'):
        check, reached = refresh.HomeAddressRefresh._verify, []
        def fail(self: Any, receipt: Any, *, old: bool) -> None:
            if not old and not reached and failure == 'lost-rule':
                wanted = native.rule(28443, 'tcp', subnet=subnet, address=v.head.dial_ip)
                native.rules[:] = [rule for rule in native.rules if native.Rule.match(rule, wanted) != 0]
                reached.append(True)
            check(self, receipt, old=old)
            if not old and not reached and failure == 'recheck':
                reached.append(True)
                raise OSError('synthetic final recheck failure')
        monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', fail)
    fixed = ('/etc/happyranch/connector.json', '/etc/happyranch/control-ca.pem',
             '/etc/happyranch/headscale/server.key', '/etc/happyranch/headscale/server.crt',
             '/var/lib/happyranch-tsnet-sidecar/credential.consumed')
    before = {p: v.path(p).read_bytes() for p in fixed}
    mints = list(v.mints)
    if failure.endswith('-owned'):
        from runtime.remote_access import home_firewall, host_firewall
        ownership = backend._transactions.read_optional().firewall
        commands = list(native.commands)
        native.active = False
        with monkeypatch.context() as unavailable:
            unavailable.setattr(home_firewall, 'host_firewall', SimpleNamespace(observe_ufw=lambda **kw:
                host_firewall.UFWObservation('unknown', failure.removesuffix('-owned'))))
            assert v.refresh_call() == {'outcome': 'uncertain'}
        assert native.commands == commands and backend._transactions.read_optional().firewall == ownership
        assert v.receipts.current() == v.initial and v.fence.read()['state'] == 'closed'
        native.active = True
    assert v.refresh_call() == {'outcome': 'rolled_back' if fail_recheck else 'complete'}, v.refresh_errors
    address = '192.168.1.40' if fail_recheck else v.head.dial_ip
    current = v.receipts.current()
    assert current.dial_ip == address and current.activation_generation == (0 if fail_recheck else 1)
    for key in ('release_uid', 'home_id', 'control_plane_id', 'connector_id', 'operation_id',
                'ca_der_sha256', 'local_node_stable_id', 'home_endpoint'):
        assert getattr(current, key) == getattr(v.initial, key)
    assert {p: v.path(p).read_bytes() for p in fixed} == before
    assert v.mints == mints and not v.renewals
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == address
    assert v.loaded['sidecar']['home_binding']['activation_generation'] == current.activation_generation
    assert v.loaded['headscale']['listen_addr'] == address + ':28443'
    assert json.loads(v.path('/etc/happyranch/invite-issuer.json').read_bytes())['dial_ip'] == address
    for path, digest in current.member_digests.items():
        assert hashlib.sha256(v.path(path).read_bytes()).hexdigest() == digest
    assert refresh.read_record(v.io)['phase'] == ('rolled_back' if fail_recheck else 'committed')
    assert v.fence.read()['state'] == 'open'
    if failure in ('recheck', 'lost-rule'):
        assert reached
    if native is not None:
        assert vars(foreign) == foreign_before and any(rule is foreign for rule in native.rules)
        expected = [native.rule(port, proto, address=address,
            subnet='192.168.1.0/24' if fail_recheck else subnet) for port, proto in ((28443, 'tcp'), (23478, 'udp'))]
        assert len(native.rules) == (4 if failure.startswith('collision') else 3)
        assert all(sum(native.Rule.match(rule, wanted) == 0 for rule in native.rules) == 1 for wanted in expected)
        if fail_recheck:
            assert sorted(map(repr, (vars(rule) for rule in native.rules))) == sorted(map(repr, baseline_rules))
        audit = list(map(json.loads, v.path('/var/lib/happyranch-remote-access/home-audit.jsonl').read_text().splitlines()))
        effects = [row for row in audit if row['event'] == 'refresh']
        assert len(effects) == (0 if failure.startswith('collision') or failure.endswith('-owned')
                               else 16 if fail_recheck else 8)
        assert all(effects[i]['stage'] == 'intent' and effects[i+1]['stage'] == 'outcome'
                   and effects[i+1]['outcome'] == 'succeeded' for i in range(0, len(effects), 2))


@pytest.mark.parametrize('direction,operation,index,cut', [
    (direction, operation, index, cut)
    for direction in ('forward', 'undo') for operation in ('new', 'old') for index in range(2)
    for cut in (('before-intent', 'after-intent', 'before-effect', 'readback', 'lost-reply', 'no-effect')
                if direction == 'forward' else ('before-effect', 'readback', 'lost-reply', 'no-effect'))])
def test_refresh_firewall_effect_recovers_prior_generation(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, direction: str, operation: str, index: int, cut: str) -> None:
    """D6/U: each native tuple and second compensation failure retains undo.

    Observable: durable intent at the native boundary; exact old rules and full
    disk/loaded generation after a fresh-owner recovery, with a terminal/open
    record and no remint or CA/identity change. Regression: omit an intent,
    trust CLI exit without effect/readback, lose undo after a second failure,
    or skip old-rule restoration/new-rule cleanup. The migration success table
    does not interrupt individual rules or their compensation. Shared journal
    IO cuts are already covered, so undo does not duplicate that writer table.
    NativeUFW uses the shipped worker/distro matcher; no production test seam.
    """
    from copy import deepcopy
    from runtime.remote_access import headscale_service, home_address_refresh as refresh, home_firewall
    from runtime.remote_access.home_activation import HomeActivationStore
    from runtime.remote_access.home_headscale import LANInterface, LANDefaultRoute
    from scripts.test_home_firewall import NativeUFW
    v = refresh_composition
    native = NativeUFW(v, monkeypatch)
    v.head.dial_ip = '192.168.1.40'
    monkeypatch.setattr(headscale_service, 'collect_lan_inventory', lambda: (
        (LANInterface(2, True, False, (v.head.dial_ip,), (24,)),),
        (LANDefaultRoute(2, v.head.dial_ip),)))
    backend = h.HomeActivationBackend(io=v.io)
    with backend._transactions.locked():
        backend._firewall().enable()
    v.head.dial_ip = '192.168.1.41'
    native.bindings.add(('192.168.1.0/24', v.head.dial_ip))
    # Same reserved tag/port with another destination, plus an unrelated rule:
    # exact tuple ownership must not collapse into comment-only cleanup.
    native.rules.extend((native.rule(28443, 'tcp', address='192.168.1.99'),
                         native.rule(65000, 'tcp', comment='operator-managed')))
    rules = deepcopy([vars(rule) for rule in native.rules])
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    loaded, mints, trust = deepcopy(v.loaded), list(v.mints), v.trust.load()
    target_ip = '192.168.1.41' if operation == 'new' else '192.168.1.40'
    key = 'added' if operation == 'new' else 'removed'
    target_action = ('add' if operation == 'new' else 'remove') if direction == 'forward' else (
        'remove' if operation == 'new' else 'add')
    write, ufw, firewall = refresh.HomeAddressRefresh._write_record, home_firewall._ufw, refresh.HomeAddressRefresh._firewall
    verify, cli, match = refresh.HomeAddressRefresh._verify, native.cli, native.Rule.match
    reached, after_cli, unverified, intents = [], [], [], []
    in_undo = False
    selected = False

    def fail() -> None:
        reached.append((direction, operation, index, cut))
        raise Crash()

    def writing(self: Any) -> None:
        previous = refresh.read_record(self.io)
        chosen = (not reached and direction == 'forward' and previous is not None
                  and not previous['firewall'].get(key, [False, False])[index]
                  and self.record['firewall'].get(key, [False, False])[index])
        if chosen and cut == 'before-intent':
            fail()
        write(self)
        if chosen and cut == 'after-intent':
            fail()

    def applying(self: Any, *, undo: bool) -> None:
        nonlocal in_undo
        in_undo = undo
        try:
            firewall(self, undo=undo)
        finally:
            in_undo = False

    def command(action: str, subnet: str, address: str, port_index: int, **kw: Any) -> dict:
        nonlocal selected
        selected = (not reached and in_undo == (direction == 'undo')
                    and (action, address, port_index) == (target_action, target_ip, index))
        try:
            if selected:
                intents.append(refresh.read_record(v.io)['firewall'][key][index])
            if selected and cut == 'before-effect':
                fail()
            if selected and cut == 'no-effect':
                reached.append((direction, operation, index, cut))
                native.discard_added_rule = action == 'add'
                native.keep_deleted_rule = action == 'remove'
            result = ufw(action, subnet, address, port_index, **kw)
            if selected and cut == 'no-effect':
                unverified.append(result)
            if selected and cut == 'lost-reply':
                fail()
            return result
        finally:
            native.discard_added_rule = native.keep_deleted_rule = False
            selected = False

    def effect(*args: Any, **kw: Any) -> None:
        try:
            cli(*args, **kw)
        finally:
            if selected and cut == 'readback':
                after_cli.append(True)

    def matching(left: Any, right: Any) -> int:
        if selected and after_cli and not reached and cut == 'readback':
            fail()
        return match(left, right)

    def checking(self: Any, receipt: Any, *, old: bool) -> None:
        verify(self, receipt, old=old)
        if direction == 'undo' and not old:
            raise OSError('synthetic forward failure to reach compensation')

    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_write_record', writing)
        fault.setattr(refresh.HomeAddressRefresh, '_firewall', applying)
        fault.setattr(refresh.HomeAddressRefresh, '_verify', checking)
        fault.setattr(home_firewall, '_ufw', command)
        fault.setattr(native, 'cli', effect)
        fault.setattr(native.Rule, 'match', matching)
        if cut == 'no-effect':
            assert v.refresh_call() == {'outcome': 'uncertain' if direction == 'undo' else 'rolled_back'}
        else:
            with pytest.raises(Crash):
                v.refresh_call()
    assert reached == [(direction, operation, index, cut)], 'selected firewall cut was not reached'
    if cut not in ('before-intent', 'after-intent'):
        assert intents == [True], 'native effect preceded durable intent'
    assert not unverified, 'native effect without exact readback was acknowledged'
    record = refresh.read_record(v.io)
    if cut == 'no-effect' and direction == 'forward':
        assert record['phase'] == 'rolled_back' and v.fence.read()['state'] == 'open'
    else:
        assert record['phase'] not in ('committed', 'rolled_back') and v.fence.read()['state'] == 'closed'
        v.receipts = HomeActivationStore(root=v.root, root_owner=v.io.root_owner)
        v.lifecycle = h.HelperLifecycleBackend(v.io)
        assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert sorted(map(repr, (vars(rule) for rule in native.rules))) == sorted(map(repr, rules))
    assert v.loaded == loaded and v.receipts.current() == v.initial
    assert v.mints == mints and v.trust.load() == trust and not v.renewals
    final = refresh.read_record(v.io)
    assert final['phase'] == 'rolled_back' and final['operation_id'] == record['operation_id']
    assert final['firewall']['added'] == final['firewall']['removed'] == [False, False]
    assert v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('case,index', [('untagged', 0), ('foreign-comment', 1), ('deny', 0), ('log', 1),
                                       ('inactive', 0), ('absent', 1), ('subnet-rejected', 0),
                                       ('subnet-between-rules', 1)])
def test_refresh_firewall_inspection_race_preserves_foreign_rules(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, case: str, index: int) -> None:
    """R7-D7/D8: late collision/activity/subnet evidence cannot yield ready.

    Observable: the worker reaches a fresh post-inspection rule set; no
    colliding add is issued, all foreign rule fields survive, and prior disk,
    loaded state and ownership recover. Unknown old-rule availability stays
    closed until native observation returns. Regression: trust only refresh's
    first inspection, delete by comment/port alone, or turn old ownership into
    a skip. Existing collision/inactive rows fail before this reached race.
    Fixed reserved-tag exact matches retain existing F3 ownership semantics;
    these cases specifically exercise unowned comment/action/log shapes.
    All substitutions are existing native fixture boundaries, no product seam.
    """
    from copy import deepcopy
    import errno
    from runtime.remote_access import headscale_service, home_address_refresh as refresh, home_firewall
    from runtime.remote_access.home_headscale import LANInterface, LANDefaultRoute
    from scripts.test_home_firewall import NativeUFW
    v = refresh_composition
    native = NativeUFW(v, monkeypatch)
    v.head.dial_ip = '192.168.1.40'
    monkeypatch.setattr(headscale_service, 'collect_lan_inventory', lambda: (
        (LANInterface(2, True, False, (v.head.dial_ip,), (24,)),),
        (LANDefaultRoute(2, v.head.dial_ip),)))
    backend = h.HomeActivationBackend(io=v.io)
    with backend._transactions.locked():
        backend._firewall().enable()
    v.head.dial_ip = '192.168.1.41'
    native.bindings.add(('192.168.1.0/24', v.head.dial_ip))
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    loaded = deepcopy(v.loaded)
    old_rules = deepcopy([vars(rule) for rule in native.rules])
    commands = len(native.commands)
    ufw, firewall = home_firewall._ufw, refresh.HomeAddressRefresh._firewall
    reached, foreign = [], []

    def command(action: str, subnet: str, address: str, port_index: int, **kw: Any) -> dict:
        result = ufw(action, subnet, address, port_index, **kw)
        if (case == 'subnet-between-rules' and not reached
                and (action, address, port_index) == ('add', '192.168.1.41', 0)):
            assert result['mutated'] and result['active']
            reached.append(True)
            fault.setattr(home_firewall, 'selected_subnet', lambda address: None)
        elif (case != 'subnet-between-rules' and not reached
                and action == 'inspect' and address == '192.168.1.41' and port_index == index):
            assert result['active'] and result['states'][index] == 'missing'
            reached.append(True)
            if case in ('inactive', 'absent'):
                native.active = False
                if case == 'absent':
                    native.lock_error = errno.ENOENT
            else:
                port, protocol = ((28443, 'tcp'), (23478, 'udp'))[index]
                rule = native.rule(port, protocol, address=address,
                    comment='' if case == 'untagged' else 'operator-managed' if case == 'foreign-comment'
                    else 'happyranch-home-headscale', action='deny' if case == 'deny' else 'allow', log=case == 'log')
                foreign.append(deepcopy(vars(rule)))
                native.rules.append(rule)
        return result

    def applying(self: Any, *, undo: bool) -> None:
        if not undo and case == 'subnet-rejected':
            reached.append(True)
            # Initial capture, cancellation and route binding were valid. The
            # firewall's independent kernel-prefix lookup now loses evidence.
            fault.setattr(home_firewall, 'selected_subnet', lambda address: None)
        firewall(self, undo=undo)

    with monkeypatch.context() as fault:
        fault.setattr(home_firewall, '_ufw', command)
        fault.setattr(refresh.HomeAddressRefresh, '_firewall', applying)
        result = v.refresh_call()
    assert reached == [True], 'late firewall boundary was not reached'
    if case in ('inactive', 'absent'):
        assert not native.active and native.lock_error == (errno.ENOENT if case == 'absent' else None)
        assert result == {'outcome': 'uncertain'} and v.fence.read()['state'] == 'closed'
        assert refresh.read_record(v.io)['phase'] not in ('committed', 'rolled_back')
        assert refresh.read_record(v.io)['firewall']['removed'] == [False, False]
        native.active, native.lock_error = True, None
        assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
    else:
        assert result == {'outcome': 'rolled_back'}, v.refresh_errors
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert v.loaded == loaded and v.receipts.current() == v.initial
    assert sorted(map(repr, (vars(rule) for rule in native.rules))) == sorted(map(repr, old_rules + foreign))
    assert not any(args[1] == 'allow' and args[args.index('to') + 1] == '192.168.1.41'
                   and args[args.index('port') + 1] == str(((28443, 'tcp'), (23478, 'udp'))[index][0])
                   for args in native.commands[commands:])
    assert refresh.read_record(v.io)['phase'] == 'rolled_back' and v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('case', ['unchanged', 'no-route', 'ecmp', 'down', 'unknown-interface', 'non-private'])
def test_refresh_requires_changed_unique_kernel_address(refresh_composition: Any, case: str) -> None:
    """R2: refresh rejects unusable or unchanged host inventory before effects.

    The actual PR1 kernel collector/selector runs against the existing UAPI
    fixture. Observe complete protected inventory, no journal/fence, no unit,
    certificate or invite effect. A cached address replacing fresh selection
    would start an operation. The PR1 selector table alone does not compose
    with refresh capture/dispatch; this table adds no native or production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh, headscale_service
    v = refresh_composition
    expected = v.lifecycle.capture('RefreshHomeAddress', os.getuid())
    if case == 'unchanged': v.head.dial_ip = v.initial.dial_ip
    elif case == 'non-private': v.head.dial_ip = '203.0.113.41'
    else: v.head.kernel_case = case
    before, calls, grants = staged_inventory(v.fixture), list(v.calls), v.trust.load()
    with pytest.raises((ValueError, InstallerError, headscale_service.HeadscaleServiceError)):
        v.lifecycle.dispatch('RefreshHomeAddress', os.getuid(), 'refresh', expected,
            deadline=time.monotonic() + 480, before_commit=lambda: None)
    assert staged_inventory(v.fixture) == before
    assert refresh.read_record(v.io) is None and v.fence.read() is None
    assert v.calls == calls and not v.renewals and v.trust.load() == grants
    assert v.receipts.current() == v.initial
    assert v.loaded['headscale']['listen_addr'] == v.initial.dial_ip + ':28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == v.initial.dial_ip


@pytest.mark.parametrize('boundary,drift', [
    ('cancel', 'address'), ('cancel', 'interface'),
    ('member', 'prefix'), ('member', 'absent'), ('member', 'ambiguous'),
    ('recheck', 'address'), ('recheck', 'interface'), ('recheck', 'prefix'),
    ('recheck', 'absent'), ('recheck', 'ambiguous'),
])
def test_refresh_late_kernel_drift_restores_prior_generation(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, boundary: str, drift: str) -> None:
    """R7-D1/D2/D3: reached route drift cannot publish or commit cached capture.

    Regression: omit the selection check after cancellation, per member or at
    final verification. Initial selection refusals and D6's per-rule table do
    not own these later boundaries. No production test seam or fixture undo.
    """
    from runtime.remote_access import headscale_service, home_address_refresh as refresh
    v = refresh_composition
    baseline = {path: v.path(path).read_bytes() for path in refresh.MEMBERS}
    interfaces, routes = headscale_service.collect_lan_inventory()
    reached, forward_after, quiesce_after = [], [], []
    cancel, publish, verify, quiesce = (getattr(refresh.HomeAddressRefresh, name) for name in
        ('_cancel', '_publish_member', '_verify', '_quiesce'))
    def change() -> None:
        assert v.fence.read()['state'] == 'closed'
        assert refresh.read_record(v.io)['cancelled']
        reached.append((boundary, drift))
        changed_interfaces, changed_routes = interfaces, routes
        if drift == 'address':
            changed_interfaces = tuple(replace(i, addresses=tuple('192.168.1.42' if a == '192.168.1.41' else a
                for a in i.addresses)) for i in interfaces)
            changed_routes = tuple(replace(r, source_ip='192.168.1.42') if r.source_ip == '192.168.1.41' else r for r in routes)
        if drift == 'interface':
            changed_interfaces = tuple(replace(i, index=i.index + 10) for i in interfaces)
            changed_routes = tuple(replace(r, interface_index=r.interface_index + 10) for r in routes)
        if drift == 'prefix':
            changed_interfaces = tuple(replace(i, prefix_lengths=tuple(25 for _ in i.addresses)) for i in interfaces)
        if drift == 'absent':
            changed_routes = ()
        if drift == 'ambiguous':
            changed_routes = routes * 2
        monkeypatch.setattr(headscale_service, 'collect_lan_inventory', lambda: (changed_interfaces, changed_routes))
    def cancelling(self: Any) -> None:
        cancel(self)
        if boundary == 'cancel' and not reached:
            change()
    def publishing(self: Any, path: str, *, new: bool) -> None:
        if new and reached:
            forward_after.append(path)
        publish(self, path, new=new)
        if boundary == 'member' and new and path == '/etc/happyranch/invite-issuer.json' and not reached:
            assert v.path(path).read_bytes() != baseline[path], 'drift preceded actual publication'
            change()
    def checking(self: Any, receipt: Any, *, old: bool) -> None:
        if boundary == 'recheck' and not old and not reached:
            assert v.loaded['headscale']['listen_addr'] == '192.168.1.41:28443'
            assert v.loaded['sidecar']['control_tls']['dial_ip'] == '192.168.1.41'
            change()
        verify(self, receipt, old=old)
    def quiescing(self: Any) -> None:
        if reached and self.record['phase'] != 'rollback':
            quiesce_after.append(self.record['phase'])
        quiesce(self)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_cancel', cancelling)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_publish_member', publishing)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', checking)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_quiesce', quiescing)
    assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
    assert reached == [(boundary, drift)]
    assert not forward_after, 'cached selection published a member after route drift'
    assert not quiesce_after, 'cached selection started forward quiescence after cancellation drift'
    assert {path: v.path(path).read_bytes() for path in refresh.MEMBERS} == baseline
    assert v.receipts.current() == v.initial and refresh.read_record(v.io)['phase'] == 'rolled_back'
    assert v.fence.read()['state'] == 'open'
    assert v.loaded['headscale']['listen_addr'] == '192.168.1.40:28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == '192.168.1.40'
    assert {path: v.path(path).read_bytes() for path in v.native_authority} == v.native_authority


@pytest.mark.parametrize('stale', ['headscale', 'sidecar', 'certificate'])
def test_refresh_stale_loaded_state_cannot_commit(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, stale: str) -> None:
    """R4/D8: matching disk receipts cannot substitute for loaded observation.

    Regression: skip independent ports/node observation in _verify. The generic
    recheck fault raises an exception itself; this case needs the real guard to
    detect a stale loaded value. No production seam or fixture compensation.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    if stale == 'certificate':
        v.head.materializer_due = True
    baseline = {path: v.path(path).read_bytes() for path in refresh.MEMBERS}
    verify, reached = refresh.HomeAddressRefresh._verify, []
    def checking(self: Any, receipt: Any, *, old: bool) -> None:
        if not old and not reached:
            assert v.receipts.current().dial_ip == '192.168.1.41'
            assert v.loaded['headscale']['listen_addr'] == '192.168.1.41:28443'
            assert v.loaded['sidecar']['home_binding']['activation_generation'] == 1
            if stale == 'headscale':
                v.loaded['headscale']['listen_addr'] = '192.168.1.40:28443'
            elif stale == 'sidecar':
                v.loaded['sidecar']['home_binding']['activation_generation'] = 0
            else:
                assert v.loaded['cert'] != baseline['/etc/happyranch/headscale/server.crt']
                v.loaded['cert'] = baseline['/etc/happyranch/headscale/server.crt']
            reached.append(stale)
        verify(self, receipt, old=old)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', checking)
    assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
    assert reached == [stale]
    assert {path: v.path(path).read_bytes() for path in refresh.MEMBERS} == baseline
    assert v.receipts.current() == v.initial and refresh.read_record(v.io)['phase'] == 'rolled_back'
    assert v.fence.read()['state'] == 'open'
    assert v.loaded['headscale']['listen_addr'] == '192.168.1.40:28443'
    assert v.loaded['sidecar']['home_binding']['activation_generation'] == 0
    assert v.loaded['cert'] == baseline['/etc/happyranch/headscale/server.crt']


@pytest.mark.parametrize('drift', ['member-bytes', 'member-mode', 'parent-mode',
    'release-uid', 'source-token', 'activation-generation', 'unit-provenance'])
def test_refresh_late_custody_drift_stays_closed(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, drift: str) -> None:
    """R7-D4/D5: foreign custody/source cannot be overwritten or called ready.

    Regression: remove the member reader's foreign-byte/custody guard or the
    final full admission check. Initial refusal and pending-temp tables never
    rotate a valid final/source after cancellation/effects. The test restores
    only its own injected object; production performs every undo. No test seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    baseline = {path: v.path(path).read_bytes() for path in refresh.MEMBERS}
    cancel, verify, native = refresh.HomeAddressRefresh._cancel, refresh.HomeAddressRefresh._verify, v.io._run
    reached, injected = [], {}
    late = drift in ('activation-generation', 'unit-provenance')
    def change() -> None:
        assert v.fence.read()['state'] == 'closed'
        assert refresh.read_record(v.io)['cancelled']
        reached.append(drift)
        if drift == 'unit-provenance':
            return
        path = (v.fixture.token if drift == 'source-token' else
                v.path('/etc/happyranch/headscale') if drift == 'parent-mode' else
                v.path('/etc/happyranch/release-daemon.json') if drift == 'release-uid' else
                v.path(ACTIVATION_PATH) if drift == 'activation-generation' else
                v.path('/etc/happyranch/sidecar.json'))
        injected.update(path=path, mode=stat.S_IMODE(path.stat().st_mode))
        if drift.endswith('-mode'):
            path.chmod(0o755 if drift == 'parent-mode' else 0o600)
            injected['changed_mode'] = stat.S_IMODE(path.stat().st_mode)
        else:
            original = path.read_bytes()
            injected['original'] = original
            if drift == 'release-uid':
                raw = json.loads(original)
                raw['uid'] += 1
                changed = json.dumps(raw).encode()
            elif drift == 'activation-generation':
                raw = json.loads(original)
                raw['activation_generation'] += 1
                changed = json.dumps(raw).encode()
            else:
                changed = original + b' test-owned foreign replacement'
            path.write_bytes(changed)
            injected['changed'] = changed
    def cancelling(self: Any) -> None:
        cancel(self)
        if not late and not reached:
            change()
    def checking(self: Any, receipt: Any, *, old: bool) -> None:
        if late and not old and not reached:
            assert v.receipts.current().dial_ip == '192.168.1.41'
            change()
        verify(self, receipt, old=old)
    def running(argv: list[str], **kw: Any) -> Any:
        code, output = native(argv, **kw)
        if reached and drift == 'unit-provenance' and argv[:3] == ['systemctl', 'show', 'happyranch-tsnet-sidecar.service']:
            output = '\n'.join('DropInPaths=/run/systemd/system/foreign.conf' if line.startswith('DropInPaths=')
                else line for line in output.splitlines())
        return code, output
    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_cancel', cancelling)
        fault.setattr(refresh.HomeAddressRefresh, '_verify', checking)
        fault.setattr(v.io, '_run', running)
        fault.setattr(v.io.manager, '_run', running)
        assert v.refresh_call() == {'outcome': 'uncertain'}, v.refresh_errors
        assert reached == [drift]
        record = refresh.read_record(v.io)
        assert record['phase'] not in ('committed', 'rolled_back')
        assert v.fence.read()['state'] == 'closed'
        if 'changed' in injected:
            assert injected['path'].read_bytes() == injected['changed'], 'refresh overwrote a foreign replacement'
        if 'changed_mode' in injected:
            assert stat.S_IMODE(injected['path'].stat().st_mode) == injected['changed_mode']
    # Remove only the injected test-side perturbation, never restore generation
    # members on behalf of the production compensation writer.
    if injected:
        if 'original' in injected:
            injected['path'].write_bytes(injected['original'])
        injected['path'].chmod(injected['mode'])
    v.reconstruct()
    assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
    assert refresh.read_record(v.io)['operation_id'] == record['operation_id']
    assert refresh.read_record(v.io)['phase'] == 'rolled_back' and v.fence.read()['state'] == 'open'
    assert {path: v.path(path).read_bytes() for path in refresh.MEMBERS} == baseline
    assert v.receipts.current() == v.initial
    assert {path: v.path(path).read_bytes() for path in v.native_authority} == v.native_authority


@pytest.mark.parametrize('point', ['_fence', '_ack', '_cancel', '_quiesce', '_renew',
                                  '_firewall', '_restart', '_verify'])
@pytest.mark.parametrize('edge', ['before', 'after'])
def test_refresh_failure_restores_prior_loaded_generation(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, point: str, edge: str) -> None:
    """R7-O: reach every named boundary and let the real owner compensate.

    Regression: discard undo/reopen early/omit rollback restart. Existing failed
    Enable has no prior ready generation. No test-only production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    native, reached = getattr(refresh.HomeAddressRefresh, point), []
    def fail(self: Any, *args: Any, **kw: Any) -> Any:
        if reached:
            return native(self, *args, **kw)
        reached.append(True)
        if edge == 'after': native(self, *args, **kw)
        raise OSError('synthetic refresh cut')
    monkeypatch.setattr(refresh.HomeAddressRefresh, point, fail)
    assert v.refresh_call() == {'outcome': 'rolled_back'}
    assert reached and {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert v.receipts.current() == v.initial
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == '192.168.1.40'
    assert v.loaded['headscale']['listen_addr'] == '192.168.1.40:28443'
    assert v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('member,direction', [(member, direction) for member in (
    '/etc/happyranch/sidecar.json', '/etc/happyranch/invite-issuer.json',
    '/etc/happyranch/headscale/config.yaml', '/etc/happyranch/headscale/derp.yaml',
    '/var/lib/happyranch-remote-access/headscale-publication.json',
    '/var/lib/happyranch-remote-access/home-activation-txn.json',
    '/var/lib/happyranch-remote-access/home-activation.json',
    '/etc/happyranch/headscale/server.key', '/etc/happyranch/headscale/server.crt',
) for direction in ('publish', 'rollback')] + [
    ('/var/lib/happyranch-remote-access/home-ca/' + name, 'rollback')
    for name in ('leaf.key', 'leaf.pem')])
@pytest.mark.parametrize('cut', ['create', 'chown', 'partial-write', 'before-file-fsync', 'file-fsync',
                                 'before-rename', 'after-rename', 'before-directory-fsync', 'directory-fsync'])
def test_refresh_member_cut_recovers_prior_generation(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, member: str, cut: str, direction: str) -> None:
    """D5/U: real member IO cuts recover through a fresh authorized invocation.

    Observable: byte-identical complete prior generation, independently loaded
    services, durable rollback/open fence and no operation-owned temp residue.
    Regression: leave a temp when final already matches, reject an interrupted
    prefix/empty temp, or choose forward replay on recovery. The ordinary error
    table never interrupts individual writes or compensation. Only test-side
    filesystem faults and the existing native venue; no production test seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    from runtime.remote_access.home_activation import HomeActivationStore
    v = refresh_composition
    if member.endswith(('/server.key', '/server.crt', '/leaf.key', '/leaf.pem')):
        v.head.materializer_due = True
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    native_publish, native_verify = refresh.HomeAddressRefresh._publish_member, refresh.HomeAddressRefresh._verify
    active, reached, renamed = [], [], []
    pending_fds = set()
    pending_paths = []
    native_open, native_fdopen = os.open, os.fdopen
    native_chown, native_sync = os.fchown, os.fsync
    native_rename = v.io._rename_provision_entry

    def fail() -> None:
        reached.append(True)
        raise Crash()

    def publish(self: Any, path: str, *, new: bool) -> None:
        if path == member and new == (direction == 'publish') and not reached:
            active.append(True)
            try:
                native_publish(self, path, new=new)
            finally:
                active.pop()
        else:
            native_publish(self, path, new=new)

    def opened(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        descriptor = native_open(path, flags, *args, **kwargs)
        if active and str(path).startswith('.refresh-') and flags & os.O_CREAT:
            pending_fds.add(descriptor)
            pending_paths.append(v.path(member).with_name(str(path)))
            if cut == 'create':
                os.close(descriptor)  # A crashed process would close its fd.
                fail()
        return descriptor

    def chown(descriptor: int, uid: int, gid: int) -> None:
        native_chown(descriptor, uid, gid)
        if active and descriptor in pending_fds and cut == 'chown':
            fail()

    class PartialWrite:
        def __init__(self, stream: Any) -> None: self.stream = stream
        def __enter__(self) -> Any: return self
        def __exit__(self, *args: Any) -> None: self.stream.close()
        def write(self, data: bytes) -> None:
            self.stream.write(data[:max(1, len(data) // 2)])
            self.stream.flush()
            fail()

    def fdopen(descriptor: int, *args: Any, **kwargs: Any) -> Any:
        stream = native_fdopen(descriptor, *args, **kwargs)
        return PartialWrite(stream) if active and descriptor in pending_fds and cut == 'partial-write' else stream

    def sync(descriptor: int) -> None:
        if active and ((cut == 'before-file-fsync' and stat.S_ISREG(os.fstat(descriptor).st_mode)
                        and descriptor in pending_fds) or
                       (cut == 'before-directory-fsync' and renamed and stat.S_ISDIR(os.fstat(descriptor).st_mode))):
            fail()
        native_sync(descriptor)
        if active and ((cut == 'file-fsync' and stat.S_ISREG(os.fstat(descriptor).st_mode)
                        and descriptor in pending_fds) or
                       (cut == 'directory-fsync' and renamed and stat.S_ISDIR(os.fstat(descriptor).st_mode))):
            fail()

    def rename(parent: int, source: str, target: str, **kwargs: Any) -> None:
        if active and cut == 'before-rename': fail()
        native_rename(parent, source, target, **kwargs)
        if active:
            renamed.append(True)
            if cut == 'after-rename': fail()

    def verify(self: Any, receipt: Any, *, old: bool) -> None:
        if direction == 'rollback' and not old:
            raise OSError('synthetic forward verification refusal')
        native_verify(self, receipt, old=old)

    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_publish_member', publish)
        fault.setattr(refresh.HomeAddressRefresh, '_verify', verify)
        fault.setattr(os, 'open', opened)
        fault.setattr(os, 'fdopen', fdopen)
        fault.setattr(os, 'fchown', chown)
        fault.setattr(os, 'fsync', sync)
        fault.setattr(v.io, '_rename_provision_entry', rename)
        with pytest.raises(Crash):
            v.refresh_call()
    assert reached, 'member cut was not reached'
    _settled_address_readonly(v, 'uncertain', monkeypatch)
    record = refresh.read_record(v.io)
    assert record['phase'] not in ('committed', 'rolled_back')
    assert v.fence.read()['state'] == 'closed'
    # Reconstruct all owners and both private listeners, retaining the
    # independently loaded native state rather than a receipt-derived oracle.
    v.reconstruct()
    assert v.refresh_call() == {'outcome': 'rolled_back'}
    assert not {p for p in refresh.MEMBERS if v.path(p).read_bytes() != baseline[p]}
    assert v.receipts.current() == v.initial
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == '192.168.1.40'
    assert v.loaded['headscale']['listen_addr'] == '192.168.1.40:28443'
    assert refresh.read_record(v.io)['operation_id'] == record['operation_id']
    assert refresh.read_record(v.io)['phase'] == 'rolled_back'
    assert v.fence.read()['state'] == 'open'
    assert pending_paths and not any(path.exists() for path in pending_paths)
    assert {path: v.path(path).read_bytes() for path in v.native_authority} == v.native_authority


@pytest.mark.parametrize('refresh_composition', [
    {'remaining': 365 * 86400}, {'remaining': 90 * 86400 + 1},
    {'remaining': 90 * 86400, 'due': True}, {'remaining': 89 * 86400, 'due': True, 'rollback': True},
    {'remaining': -1, 'due': True},
    {'remaining': 300, 'due': True, 'refuse': True},
    {'remaining': 14 * 86400, 'ca_remaining': 20 * 86400, 'due': True, 'refuse': True},
    pytest.param({'remaining': 365 * 86400, 'late_expiry': True}, id='expired-during-recovery-fresh'),
    pytest.param({'remaining': 89 * 86400, 'due': True, 'late_expiry': True}, id='expired-during-recovery-renewed'),
], indirect=True)
def test_refresh_due_leaf_keeps_ca_and_usable_rollback(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """R8a/c/d: native due status and usable prior leaf, also on recovery.

    Observe actual crypto/file/loaded TLS pairs and all generation digests;
    regressions renew early, change CA, skip renewal or restore only served data.
    Go TestSameCARenewal owns the exact scheduling algorithm. This composition
    owns the materializer result at refresh and later-failure undo, absent from
    that crypto keeper and the earlier fresh-only generation table. No seam.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    options = request.node.callspec.params['refresh_composition']
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    effects = list(v.calls)
    ca = v.path('/var/lib/happyranch-remote-access/home-ca/ca.pem')
    private = ca.with_name('ca.key')
    fixed = [(p.read_bytes(), p.stat()) for p in (ca, private)]
    protected_read = v.io._read_file
    def public_or_leaf(parent: int, name: str, **kw: Any) -> bytes:
        assert name != 'ca.key', 'refresh must never read the CA private key'
        return protected_read(parent, name, **kw)
    monkeypatch.setattr(v.io, '_read_file', public_or_leaf)
    verify, reached = refresh.HomeAddressRefresh._verify, []
    class Crash(BaseException): pass
    def reject(self: Any, receipt: Any, *, old: bool) -> None:
        verify(self, receipt, old=old)
        if options.get('late_expiry') and not old:
            reached.append(True)
            raise Crash()
        if options.get('rollback') and not old:
            reached.append(True)
            raise OSError('synthetic failure after renewed leaf is served')
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', reject)
    if options['remaining'] < 0 or options.get('refuse'):
        with pytest.raises(ValueError):
            v.refresh_call()
        assert refresh.read_record(v.io) is None and v.fence.read() is None
        assert not v.renewals and {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        assert v.calls == effects
    elif options.get('late_expiry'):
        with pytest.raises(Crash):
            v.refresh_call()
        assert reached and v.fence.read()['state'] == 'closed'
        original = refresh.read_record(v.io)
        assert original['phase'] == 'verifying'
        renewed = len(v.renewals)
        expiry = x509.load_pem_x509_certificate(baseline['/etc/happyranch/headscale/server.crt']).not_valid_after_utc
        from datetime import timedelta
        class ExpiredClock(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> datetime:
                return (expiry + timedelta(seconds=1)).astimezone(tz)
        v.receipts = HomeActivationStore(root=v.root, root_owner=v.io.root_owner)
        v.lifecycle = h.HelperLifecycleBackend(v.io)
        with monkeypatch.context() as clock:
            clock.setattr(refresh, 'datetime', ExpiredClock)
            with pytest.raises(refresh.RefreshRefused):
                v.refresh_call()
            retained = refresh.read_record(v.io)
            assert retained['operation_id'] == original['operation_id'] and retained['phase'] == 'rollback'
            assert v.fence.read()['state'] == 'closed' and len(v.renewals) == renewed
            assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        # No real clock is rewound: the simulated valid-prior-state assumption
        # returns, allowing the SAME retained undo to finish without renewal.
        assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
        assert refresh.read_record(v.io)['operation_id'] == original['operation_id']
        assert refresh.read_record(v.io)['phase'] == 'rolled_back' and v.fence.read()['state'] == 'open'
        assert len(v.renewals) == renewed
    else:
        rollback = options.get('rollback', False)
        assert v.refresh_call() == {'outcome': 'rolled_back' if rollback else 'complete'}, v.refresh_errors
        assert len(v.renewals) == int(options.get('due', False)), 'renew exactly when native status is due'
        assert bool(reached) == rollback
        if rollback:
            assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        elif options.get('due'):
            assert v.path('/etc/happyranch/headscale/server.crt').read_bytes() != baseline['/etc/happyranch/headscale/server.crt']
        else:
            assert v.path('/etc/happyranch/headscale/server.crt').read_bytes() == baseline['/etc/happyranch/headscale/server.crt']
        assert v.fence.read()['state'] == 'open'
    assert [(p.read_bytes(), p.stat()) for p in (ca, private)] == fixed
    stage = v.path('/var/lib/happyranch-remote-access/home-ca')
    assert v.loaded['cert'] == v.path('/etc/happyranch/headscale/server.crt').read_bytes() == (stage / 'leaf.pem').read_bytes()
    assert v.loaded['key'] == v.path('/etc/happyranch/headscale/server.key').read_bytes() == (stage / 'leaf.key').read_bytes()
    leaf = x509.load_pem_x509_certificate(v.loaded['cert'])
    leaf.verify_directly_issued_by(x509.load_pem_x509_certificate(ca.read_bytes()))
    assert list(leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value) == [x509.DNSName('control.happyranch.invalid')]
    key = serialization.load_pem_private_key(v.loaded['key'], password=None)
    assert leaf.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) == key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    current = v.receipts.current()
    assert all(hashlib.sha256(v.path(p).read_bytes()).hexdigest() == digest for p, digest in current.member_digests.items())
    for name in ('home_id', 'control_plane_id', 'connector_id', 'operation_id', 'ca_der_sha256', 'home_endpoint', 'local_node_stable_id'):
        assert getattr(current, name) == getattr(v.initial, name)


@pytest.mark.parametrize('source', ['ca.pem', 'leaf.pem', 'leaf.key', 'status-ca', 'served-pair'])
def test_refresh_refuses_unusable_rollback_certificate_before_effects(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, source: str) -> None:
    """R8c: unusable protected staging cannot become a refresh rollback pair.

    Observe zero publication/cancellation/restart and the unchanged served pair.
    Omitting refresh's independent crypto preflight lets invalid staging cross
    the first write boundary. Native materializer/installer tables own missing
    and unsafe-custody source shapes; this composes valid custody with invalid
    crypto or a mismatched private key. No production seam.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    stage = v.path('/var/lib/happyranch-remote-access/home-ca')
    data = (ed25519.Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        if source == 'leaf.key' else b'invalid synthetic certificate')
    if source == 'status-ca':
        native = v.io._run
        def run(args: list[str], **kw: Any) -> tuple[int, str]:
            code, output = native(args, **kw)
            if args[0].endswith('happyranch-home-ca') and args[1] == 'status':
                value = json.loads(output)
                value['ca_fingerprint'] = 'f' * 64
                output = json.dumps(value) + '\n'
            return code, output
        monkeypatch.setattr(v.io, '_run', run)
    elif source == 'served-pair':
        # A completed native renewal leaves valid same-CA staged sources;
        # until their served copies agree there is no usable complete base.
        from runtime.remote_access.headscale_service import MATERIALIZER
        assert v.head.run(['/' + MATERIALIZER, 'renew-leaf'])[0] == 0
    else:
        (stage / source).write_bytes(data)
    before, calls, grants = staged_inventory(v.fixture), list(v.calls), v.trust.load()
    renewals = list(v.renewals)
    with pytest.raises(ValueError): v.refresh_call()
    assert staged_inventory(v.fixture) == before
    assert refresh.read_record(v.io) is None and v.fence.read() is None
    assert v.calls == calls and v.renewals == renewals and v.trust.load() == grants
    assert v.receipts.current() == v.initial
    assert v.loaded['cert'] == v.path('/etc/happyranch/headscale/server.crt').read_bytes()
    assert v.loaded['key'] == v.path('/etc/happyranch/headscale/server.key').read_bytes()


@pytest.mark.parametrize('refresh_composition', [{'remaining': 89 * 86400, 'due': True}], indirect=True)
@pytest.mark.parametrize('failure', ['before-effect', 'lost-success-reply', 'still-due', 'other-ca', 'invalid-leaf'])
def test_refresh_materializer_failure_restores_usable_prior_pair(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    """R8b/U: native refusal or unusable renewal rolls back the complete pair.

    Observe independently loaded old TLS, complete member bytes, fixed CA inode,
    generation and OPEN terminal. Dropping compensation's final reopen strands
    these failures. Staging rename tables own interrupted IO; they do not own
    an ordinary native failure/result after completed staging. Native command
    results/file bytes use the existing fixture; no production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    stage = v.path('/var/lib/happyranch-remote-access/home-ca')
    ca_before = {name: ((stage / name).read_bytes(), (stage / name).stat()) for name in ('ca.pem', 'ca.key')}
    native, reached = v.io._run, []
    def run(args: list[str], **kw: Any) -> tuple[int, str]:
        if not (args[0].endswith('happyranch-home-ca') and args[1] == 'renew-leaf'):
            return native(args, **kw)
        reached.append(True)
        if failure == 'before-effect': return 1, '{}\n'
        code, output = native(args, **kw)
        assert code == 0
        if failure == 'lost-success-reply': return 1, '{}\n'
        value = json.loads(output)
        if failure == 'still-due': value['renewal_due'] = True
        if failure == 'other-ca': value['ca_fingerprint'] = 'f' * 64
        if failure == 'invalid-leaf': (stage / 'leaf.pem').write_bytes(b'invalid synthetic leaf')
        return 0, json.dumps(value) + '\n'
    monkeypatch.setattr(v.io, '_run', run)
    assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
    assert reached == [True] and len(v.renewals) == int(failure != 'before-effect')
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert {name: ((stage / name).read_bytes(), (stage / name).stat()) for name in ('ca.pem', 'ca.key')} == ca_before
    assert v.loaded['cert'] == baseline['/etc/happyranch/headscale/server.crt']
    assert v.loaded['key'] == baseline['/etc/happyranch/headscale/server.key']
    assert v.loaded['headscale']['listen_addr'] == v.initial.dial_ip + ':28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == v.initial.dial_ip
    assert v.receipts.current() == v.initial and refresh.read_record(v.io)['phase'] == 'rolled_back'
    assert v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('member', ['leaf.key', 'leaf.pem'])
@pytest.mark.parametrize('cut', ['create', 'chown', 'partial-write', 'file-fsync',
                                 'before-rename', 'after-rename', 'directory-fsync', 'lost-reply'])
def test_refresh_materializer_cut_recovers_staged_and_served_pair(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, member: str, cut: str) -> None:
    """R8b/U: native key-first residue must not strand complete-generation undo.

    Observe exact prior staged/served bytes, digests, loaded pair, closed/open
    fence and cleared owned native temps after actual IO interruption/reload.
    Regression: skip native-residue cleanup or staging restoration. Existing
    member table covers helper temps; Go keeper owns producer atomicWrite but
    intentionally preserves crash residue. No production test-only seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    v.head.materializer_due = True
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    staging = v.path('/var/lib/happyranch-remote-access/home-ca')
    native_open, native_chown, native_fdopen = os.open, os.fchown, os.fdopen
    native_replace, native_sync, native_run = os.replace, os.fsync, v.head.run
    active, reached, renamed, descriptors = [], [], [], set()
    def fail() -> None:
        reached.append(True)
        raise Crash()
    def run(args: list[str], **kw: Any) -> Any:
        if args[0].endswith('happyranch-home-ca') and args[1] == 'renew-leaf':
            active.append(True)
            try:
                value = native_run(args, **kw)
                if cut == 'lost-reply': fail()
                return value
            finally: active.pop()
        return native_run(args, **kw)
    def opened(path: Any, flags: int, *a: Any, **kw: Any) -> int:
        fd = native_open(path, flags, *a, **kw)
        if active and path == '.' + member + '.pending' and flags & os.O_CREAT:
            descriptors.add(fd)
            if cut == 'create':
                os.close(fd)
                fail()
        return fd
    def chown(fd: int, *a: Any) -> None:
        native_chown(fd, *a)
        if active and fd in descriptors and cut == 'chown': fail()
    class Partial:
        def __init__(self, stream: Any) -> None: self.stream = stream
        def __enter__(self) -> Any: return self
        def __exit__(self, *a: Any) -> None: self.stream.close()
        def write(self, data: bytes) -> None:
            self.stream.write(data[:max(1, len(data) // 2)])
            self.stream.flush()
            fail()
    def fdopen(fd: int, *a: Any, **kw: Any) -> Any:
        stream = native_fdopen(fd, *a, **kw)
        return Partial(stream) if active and fd in descriptors and cut == 'partial-write' else stream
    def replace(source: Any, target: Any, **kw: Any) -> None:
        selected = active and source == '.' + member + '.pending'
        if selected and cut == 'before-rename': fail()
        native_replace(source, target, **kw)
        if selected:
            renamed.append(True)
            if cut == 'after-rename': fail()
    def sync(fd: int) -> None:
        native_sync(fd)
        if active and ((fd in descriptors and stat.S_ISREG(os.fstat(fd).st_mode) and cut == 'file-fsync')
                       or (renamed and stat.S_ISDIR(os.fstat(fd).st_mode) and cut == 'directory-fsync')): fail()
    with monkeypatch.context() as fault:
        fault.setattr(v.head, 'run', run)
        fault.setattr(os, 'open', opened)
        fault.setattr(os, 'fchown', chown)
        fault.setattr(os, 'fdopen', fdopen)
        fault.setattr(os, 'replace', replace)
        fault.setattr(os, 'fsync', sync)
        with pytest.raises(Crash): v.refresh_call()
    assert reached, 'named materializer cut was not reached'
    _settled_address_readonly(v, 'uncertain', monkeypatch)
    record = refresh.read_record(v.io)
    assert record['phase'] == 'renewing' and record['renewal'] and v.fence.read()['state'] == 'closed'
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    v.receipts = HomeActivationStore(root=v.root, root_owner=v.io.root_owner)
    assert v.refresh_call() == {'outcome': 'rolled_back'}
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert v.receipts.current() == v.initial and v.fence.read()['state'] == 'open'
    assert set(p.name for p in staging.iterdir()) == {'ca.key', 'ca.pem', 'leaf.key', 'leaf.pem'}
    assert v.loaded['cert'] == baseline['/etc/happyranch/headscale/server.crt']
    assert v.loaded['key'] == baseline['/etc/happyranch/headscale/server.key']
    assert refresh.read_record(v.io)['operation_id'] == record['operation_id']


@pytest.mark.parametrize('drift', ['foreign-pending', 'ca-identity', 'lock'])
def test_refresh_renewal_start_intent_owns_no_prior_residue(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, drift: str) -> None:
    """D4/R8: capture and a due schedule do not authorize a producer's residue.

    Observe no materializer call, preserved foreign pending/CA/lock custody,
    closed undo, then same-operation rollback after the original owner returns.
    Regression: drop pre-start identity comparison or treat scheduled renewal
    as started. The pending table below begins after producer birth; no seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    v.head.materializer_due = True
    staging = v.path('/var/lib/happyranch-remote-access/home-ca')
    pending = staging / '.leaf.key.pending'
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    native_renew, native_stat = refresh.HomeAddressRefresh._renew, os.stat
    active, reached, held = [], [], []
    def renew(self: Any) -> None:
        reached.append(True)
        active.append(True)
        if drift == 'foreign-pending':
            pending.write_bytes(b'foreign before producer start')
            pending.chmod(0o600)
        if drift == 'lock':
            fd = os.open(staging, os.O_RDONLY | os.O_DIRECTORY)
            held.append(fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        native_renew(self)
    def statted(path: Any, *a: Any, **kw: Any) -> Any:
        info = native_stat(path, *a, **kw)
        if active and drift == 'ca-identity' and path == 'ca.key':
            fields = list(info)
            fields[1] += 1
            return os.stat_result(fields)
        return info
    try:
        with monkeypatch.context() as fault:
            fault.setattr(refresh.HomeAddressRefresh, '_renew', renew)
            fault.setattr(os, 'stat', statted)
            assert v.refresh_call() == {'outcome': 'uncertain'}
        assert reached and not v.renewals
        record = refresh.read_record(v.io)
        assert record['renewal_custody']['started'] is False and record['phase'] == 'rollback'
        assert v.fence.read()['state'] == 'closed'
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        if drift == 'foreign-pending': assert pending.read_bytes() == b'foreign before producer start'
    finally:
        for fd in held: os.close(fd)
        if drift == 'foreign-pending': pending.unlink()
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    assert v.refresh_call() == {'outcome': 'rolled_back'}
    assert refresh.read_record(v.io)['operation_id'] == record['operation_id']
    assert not v.renewals and v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('custody', ['mode', 'symlink', 'hardlink', 'oversize', 'directory',
                                    'unknown-name', 'ca-identity', 'parent-identity', 'lock',
                                    'restore-mode', 'restore-payload', 'foreign-restore'])
def test_refresh_renewal_pending_refuses_foreign_custody(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, custody: str) -> None:
    """R8b/D4: the write-ahead intent cannot authorize foreign residue cleanup.

    Observe unchanged suspect files and all final members, closed admission,
    then same-operation terminal recovery only after original custody returns.
    Regressions omit parent/CA identity, literal-name, link/mode/size or flock
    guards, or delete an unvalidated/foreign operation's compensation temp.
    Member-cut table covers valid compensation residue; native-cut table
    covers safe producer residue, not hostile substitution;
    generic installer materializer preserves all residue. No production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    v.head.materializer_due = True
    staging = v.path('/var/lib/happyranch-remote-access/home-ca')
    pending = staging / '.leaf.key.pending'
    native_open, reached = os.open, []
    def opened(path: Any, flags: int, *a: Any, **kw: Any) -> int:
        fd = native_open(path, flags, *a, **kw)
        if path == pending.name and flags & os.O_CREAT:
            os.close(fd)
            reached.append(True)
            raise Crash()
        return fd
    with monkeypatch.context() as fault:
        fault.setattr(os, 'open', opened)
        with pytest.raises(Crash): v.refresh_call()
    assert reached and pending.read_bytes() == b''
    operation = refresh.read_record(v.io)['operation_id']
    before = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    other = v.root / 'retained-native-residue'
    restoring = None
    if custody in ('restore-mode', 'restore-payload', 'foreign-restore'):
        owner = 'f' * 32 if custody == 'foreign-restore' else operation
        assert custody != 'foreign-restore' or owner != operation
        restoring = staging / ('.refresh-' + owner + '-leaf.key')
        restoring.write_bytes(b'foreign compensation bytes' if custody == 'restore-payload' else b'')
        restoring.chmod(0o644 if custody == 'restore-mode' else 0o600)
    fd = None
    if custody == 'mode': pending.chmod(0o644)
    if custody == 'symlink':
        pending.rename(other)
        pending.symlink_to(other)
    if custody == 'hardlink': os.link(pending, other)
    if custody == 'oversize': pending.write_bytes(b'X' * 4097)
    if custody == 'directory':
        pending.unlink()
        pending.mkdir(mode=0o700)
    if custody == 'unknown-name': pending.rename(staging / '.ca.key.pending')
    if custody == 'parent-identity':
        staging.rename(other)
        staging.mkdir(mode=0o700)
        for name in ('ca.key', 'ca.pem', 'leaf.key', 'leaf.pem', pending.name):
            path = staging / name
            path.write_bytes((other / name).read_bytes())
            path.chmod(0o600)
    if custody == 'lock':
        fd = os.open(staging, os.O_RDONLY | os.O_DIRECTORY)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    named = {p.name: (p.read_bytes() if p.is_file() and not p.is_symlink() else None, p.lstat())
             for p in staging.iterdir()}
    native_stat = os.stat
    def changed(path: Any, *a: Any, **kw: Any) -> Any:
        info = native_stat(path, *a, **kw)
        if path == 'ca.key':
            fields = list(info)
            fields[1] += 1
            return os.stat_result(fields)
        return info
    try:
        with monkeypatch.context() as drift:
            if custody == 'ca-identity': drift.setattr(os, 'stat', changed)
            with pytest.raises(ValueError): v.refresh_call()
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == before
        assert v.fence.read()['state'] == 'closed'
        assert {p.name: (p.read_bytes() if p.is_file() and not p.is_symlink() else None, p.lstat())
                for p in staging.iterdir()} == named
    finally:
        if restoring is not None: restoring.unlink(missing_ok=True)
        if fd is not None: os.close(fd)
        if custody == 'mode': pending.chmod(0o600)
        if custody == 'symlink':
            pending.unlink()
            other.rename(pending)
        if custody == 'hardlink': other.unlink()
        if custody == 'oversize': pending.write_bytes(b'')
        if custody == 'directory':
            pending.rmdir()
            pending.write_bytes(b'')
            pending.chmod(0o600)
        if custody == 'unknown-name': (staging / '.ca.key.pending').rename(pending)
        if custody == 'parent-identity':
            for name in ('ca.key', 'ca.pem', 'leaf.key', 'leaf.pem', pending.name): (staging / name).unlink()
            staging.rmdir()
            other.rename(staging)
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    assert v.refresh_call() == {'outcome': 'rolled_back'}
    assert refresh.read_record(v.io)['operation_id'] == operation
    assert v.fence.read()['state'] == 'open' and not pending.exists()


@pytest.mark.parametrize('cut', ['before-unlink', 'after-unlink', 'before-fsync', 'after-fsync'])
@pytest.mark.parametrize('source', ['producer', 'restore-key', 'restore-cert'])
def test_refresh_renewal_pending_second_failure_retains_undo(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, cut: str, source: str) -> None:
    """R7-U/R8b: lost cleanup acknowledgements retain undo through fresh fsync.

    Observe closed admission and unchanged staged/served generation after a
    second fault; a fresh same-operation call must sync the original staging
    directory before any restore/start, then verify/open the prior generation.
    Regressions clear intent after unlink or skip the retry's no-temp fsync,
    including cleanup of the compensation writer's own staged-key/cert temps.
    Member/native-cut tables do not interrupt their cleanup. No production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    v.head.materializer_due = True
    staging = v.path('/var/lib/happyranch-remote-access/home-ca')
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    native_open = os.open
    suffix = '-leaf.key' if source == 'restore-key' else '-leaf.pem'
    temporary = []
    def opened(path: Any, flags: int, *a: Any, **kw: Any) -> int:
        fd = native_open(path, flags, *a, **kw)
        if flags & os.O_CREAT and (path == '.leaf.pem.pending' if source == 'producer'
                else str(path).startswith('.refresh-') and str(path).endswith(suffix)):
            os.close(fd)
            temporary.append(str(path))
            raise Crash()
        return fd
    native_verify = refresh.HomeAddressRefresh._verify
    def verify(self: Any, receipt: Any, *, old: bool) -> None:
        if source != 'producer' and not old:
            raise OSError('synthetic forward verification refusal')
        native_verify(self, receipt, old=old)
    with monkeypatch.context() as fault:
        fault.setattr(os, 'open', opened)
        fault.setattr(refresh.HomeAddressRefresh, '_verify', verify)
        with pytest.raises(Crash): v.refresh_call()
    assert len(temporary) == 1 and (staging / temporary[0]).read_bytes() == b''
    intent = refresh.read_record(v.io)['operation_id']
    loaded_before = (v.loaded['cert'], v.loaded['key'])
    native_clean = refresh.HomeAddressRefresh._discard_renewal_pending
    native_unlink, native_sync = os.unlink, os.fsync
    active, reached = [], []
    def fail() -> None:
        reached.append(True)
        raise OSError('synthetic second cleanup failure')
    def clean(self: Any) -> None:
        active.append(True)
        try: native_clean(self)
        finally: active.pop()
    def unlink(name: Any, **kw: Any) -> None:
        if active and name == temporary[0] and cut == 'before-unlink': fail()
        native_unlink(name, **kw)
        if active and name == temporary[0] and cut == 'after-unlink': fail()
    def sync(fd: int) -> None:
        if active and cut == 'before-fsync': fail()
        native_sync(fd)
        if active and cut == 'after-fsync': fail()
    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_discard_renewal_pending', clean)
        fault.setattr(os, 'unlink', unlink)
        fault.setattr(os, 'fsync', sync)
        with pytest.raises(ValueError): v.refresh_call()
    assert reached and v.fence.read()['state'] == 'closed'
    assert refresh.read_record(v.io)['phase'] == 'rollback'
    assert (v.loaded['cert'], v.loaded['key']) == loaded_before
    if source == 'producer':
        assert v.loaded['cert'] == baseline['/etc/happyranch/headscale/server.crt']
    synced, restored = [], []
    native_publish = refresh.HomeAddressRefresh._publish_member
    def synced_first(fd: int) -> None:
        native_sync(fd)
        info = os.fstat(fd)
        if (info.st_dev, info.st_ino) == (staging.stat().st_dev, staging.stat().st_ino): synced.append(True)
    def publish(self: Any, path: str, *, new: bool) -> None:
        assert synced, 'native residue removal must be durable before any restore/start'
        restored.append(path)
        native_publish(self, path, new=new)
    with monkeypatch.context() as observe:
        observe.setattr(os, 'fsync', synced_first)
        observe.setattr(refresh.HomeAddressRefresh, '_publish_member', publish)
        v.lifecycle = h.HelperLifecycleBackend(v.io)
        assert v.refresh_call() == {'outcome': 'rolled_back'}
    assert synced and restored and {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert v.loaded['cert'] == baseline['/etc/happyranch/headscale/server.crt']
    assert v.loaded['key'] == baseline['/etc/happyranch/headscale/server.key']
    assert v.fence.read()['state'] == 'open' and refresh.read_record(v.io)['operation_id'] == intent


@pytest.mark.parametrize('stage,cut', [
    (stage, cut) for stage in ('initial', 'cancelling', 'cancelled', 'renewing', 'publishing', 'verifying',
                              'committed', 'rollback', 'rolled_back')
    for cut in ('create', 'chown', 'partial-write', 'before-file-fsync', 'file-fsync',
                'before-rename', 'after-rename', 'before-directory-fsync', 'directory-fsync')
] + [('exit-' + state, route) for state in ('initial-journal', 'initial-custody',
     'terminal-journal', 'terminal-custody') for route in ('refresh', 'disable')]
  + [('exit-no-history', 'disable')]
  + [('exit-' + state, 'disable') for state in ('closed', 'pending-admission', 'missing-admission')])
def test_refresh_journal_cut_recovers_final_decision(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, stage: str, cut: str) -> None:
    """D0/D2/D5/D8/D9/U: pending bytes never choose the recovery target.

    Boundary: complete independently loaded old/new generation, durable final
    decision and open admission after a fresh call; no remaining journal temp.
    Regression: reject empty initial/replacement intent, execute pending commit,
    or roll back a final committed decision. Member-cut coverage never interrupts
    the journal itself. Filesystem faults are test-side; no production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    from runtime.remote_access.home_activation import HomeActivationStore
    v = refresh_composition
    if stage.startswith('exit-'):
        # L1/L2/L4: real Refresh/Disable/Enable compositions, including the
        # first interrupted write and a next intent beside a terminal decision.
        # Final bytes own the decision; the temp never supplies an outcome.
        initial = stage.startswith('exit-initial-')
        if stage != 'exit-no-history':
            assert v.invites.dispatch('IssueInvite', os.getuid(), 'issue', v.invites.capture(os.getuid()),
                deadline=time.monotonic() + 60, before_commit=lambda: None)['result'] == 'complete'
        if not initial:
            assert v.refresh_call() == {'outcome': 'complete'}
        record = refresh.read_record(v.io)
        refresh._write_holder(v.io, dict(format='home-refresh-custody@1', owner='1' * 32,
            state='settled', record=refresh._holder_digest(v.io)), expected=None)
        pending = None
        if stage.endswith(('journal', 'custody')):
            name = refresh.NAME if stage.endswith('journal') else 'home-refresh-custody.json'
            pending = v.path('/' + refresh.DIRECTORY + '/.' + name + '.pending')
            if stage.endswith('journal'):
                v.head.dial_ip = '192.168.1.42'
                native = os.replace
                reached = []
                def interrupt(source: str, target: str, **kw: Any) -> None:
                    if source == pending.name and target == refresh.NAME:
                        reached.append(True)
                        raise Crash()
                    native(source, target, **kw)
                with monkeypatch.context() as fault:
                    fault.setattr(os, 'replace', interrupt)
                    with pytest.raises(Crash): v.refresh_call()
                assert reached and pending.exists()
                assert refresh.read_record(v.io) == record
            else:
                # Same fixed custody writer, interrupted before its first or
                # replacement rename. It cannot have forked a producer yet.
                if initial: v.path('/' + refresh.DIRECTORY + '/home-refresh-custody.json').unlink()
                native = os.replace
                reached = []
                def interrupt(source: str, target: str, **kw: Any) -> None:
                    if source == pending.name and target == 'home-refresh-custody.json':
                        reached.append(True)
                        raise Crash()
                    native(source, target, **kw)
                with monkeypatch.context() as fault:
                    fault.setattr(os, 'replace', interrupt)
                    with pytest.raises(Crash):
                        refresh._write_holder(v.io, dict(format='home-refresh-custody@1', owner='2' * 32,
                            state='running', record=refresh._holder_digest(v.io)),
                            expected=refresh._holder_record(v.io))
                assert reached and pending.exists()
            v.head.dial_ip = '192.168.1.41'
        if stage in ('exit-closed', 'exit-pending-admission', 'exit-missing-admission'):
            from runtime.remote_access import home_refresh_fence as fence
            if stage == 'exit-closed':
                fence.publish(v.io, operation_id=record['operation_id'], generation=1, state='closed')
            else:
                admission = v.path('/etc/happyranch/home-refresh/admission.json')
                if stage == 'exit-missing-admission': admission.unlink()
                else:
                    pending_admission = admission.with_name('.admission.json.pending')
                    pending_admission.write_bytes(b'{')
                    pending_admission.chmod(0o644)
            calls, inventory = list(v.calls), {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
            with pytest.raises(Exception):
                expected = v.lifecycle.capture('Disable', os.getuid())
                v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)
            with pytest.raises(Exception): v.lifecycle.capture('IssueInvite', os.getuid())
            assert v.calls == calls and {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == inventory
            assert v.refresh_call() == {'outcome': 'complete'}
            assert v.calls == calls, 'terminal reopening replayed native effects'
        elif cut == 'refresh':
            assert v.refresh_call() == {'outcome': 'complete'}
            assert not pending.exists()
            refresh._write_holder(v.io, dict(format='home-refresh-custody@1', owner='3' * 32,
                state='settled', record=refresh._holder_digest(v.io)), expected=refresh._holder_record(v.io))
        v.observers.close()
        expected = v.lifecycle.capture('Disable', os.getuid())
        assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
        assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected,
            revoke_succeeded=True) == {'outcome': 'off', 'residue': []}
        if pending is not None: assert not pending.exists()
        v.admin.users, v.admin.nodes = (), ()
        v.head.dial_ip = '192.168.1.42'
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
            deadline=time.monotonic() + 480) == {'outcome': 'ready', 'residue': []}
        assert v.receipts.current().dial_ip == '192.168.1.42'
        assert v.invites.dispatch('IssueInvite', os.getuid(), 'issue', v.invites.capture(os.getuid()),
            deadline=time.monotonic() + 60, before_commit=lambda: None)['result'] == 'complete'
        return
    if stage == 'renewing': v.head.materializer_due = True
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    journal, pending = v.path(refresh.PATH), v.path(refresh.PATH).with_name('.' + refresh.NAME + '.pending')
    write, verify = refresh.HomeAddressRefresh._write_record, refresh.HomeAddressRefresh._verify
    opened, fdopen, chown, sync, rename = os.open, os.fdopen, os.fchown, os.fsync, os.replace
    active, reached, renamed, descriptors = [], [], [], set()

    def fail() -> None:
        reached.append(True)
        raise Crash()

    def target(record: dict) -> bool:
        if stage == 'initial':
            return not journal.exists()
        if stage in ('cancelling', 'cancelled'):
            return record['phase'] == 'owned' and record['cancel_attempted'] and record['cancelled'] == (stage == 'cancelled')
        return record['phase'] == stage

    def writing(self: Any) -> None:
        if not reached and target(self.record):
            active.append(True)
            try:
                write(self)
            finally:
                active.pop()
        else:
            write(self)

    def opening(path: Any, flags: int, *args: Any, **kw: Any) -> int:
        fd = opened(path, flags, *args, **kw)
        if active and str(path) == pending.name and flags & os.O_CREAT:
            descriptors.add(fd)
            if cut == 'create':
                os.close(fd)
                fail()
        return fd

    def chowning(fd: int, uid: int, gid: int) -> None:
        chown(fd, uid, gid)
        if active and fd in descriptors and cut == 'chown':
            fail()

    class PartialWrite:
        def __init__(self, stream: Any) -> None: self.stream = stream
        def __enter__(self) -> Any: return self
        def __exit__(self, *args: Any) -> None: self.stream.close()
        def write(self, data: bytes) -> None:
            self.stream.write(data[:max(1, len(data) // 2)])
            self.stream.flush()
            fail()

    def opening_stream(fd: int, *args: Any, **kw: Any) -> Any:
        stream = fdopen(fd, *args, **kw)
        return PartialWrite(stream) if active and fd in descriptors and cut == 'partial-write' else stream

    def syncing(fd: int) -> None:
        file = stat.S_ISREG(os.fstat(fd).st_mode) and fd in descriptors
        directory = stat.S_ISDIR(os.fstat(fd).st_mode) and renamed
        if active and (cut == 'before-file-fsync' and file or cut == 'before-directory-fsync' and directory):
            fail()
        sync(fd)
        if active and (cut == 'file-fsync' and file or cut == 'directory-fsync' and directory):
            fail()

    def renaming(source: Any, destination: Any, **kw: Any) -> None:
        selected = active and source == pending.name and destination == refresh.NAME
        if selected and cut == 'before-rename': fail()
        rename(source, destination, **kw)
        if selected:
            renamed.append(True)
            if cut == 'after-rename': fail()

    def verifying(self: Any, receipt: Any, *, old: bool) -> None:
        if stage in ('rollback', 'rolled_back') and not old:
            raise OSError('synthetic forward verification failure')
        verify(self, receipt, old=old)

    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_write_record', writing)
        fault.setattr(refresh.HomeAddressRefresh, '_verify', verifying)
        fault.setattr(os, 'open', opening)
        fault.setattr(os, 'fdopen', opening_stream)
        fault.setattr(os, 'fchown', chowning)
        fault.setattr(os, 'fsync', syncing)
        fault.setattr(os, 'replace', renaming)
        with pytest.raises(Crash):
            v.refresh_call()
    assert reached, 'journal cut was not reached'
    record = refresh.read_record(v.io)
    _settled_address_readonly(v, 'changed' if record is None else 'uncertain', monkeypatch)
    if record is None:
        # No final ownership ever existed: no fence, cancellation or member
        # effect may have preceded the interrupted initial journal write.
        assert stage == 'initial' and not renamed
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        assert v.fence.read() is None
        expected = 'complete'
    else:
        expected = 'complete' if record['phase'] == 'committed' else 'rolled_back'
        if stage != 'initial':
            with pytest.raises(Exception): v.fence.require_open()
    calls, renewals = list(v.calls), list(v.renewals)
    v.receipts = HomeActivationStore(root=v.root, root_owner=v.io.root_owner)
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    assert v.refresh_call() == {'outcome': expected}
    final = refresh.read_record(v.io)
    assert final['phase'] == ('committed' if expected == 'complete' else 'rolled_back')
    if record is not None:
        assert final['operation_id'] == record['operation_id']
    if record is not None and record['phase'] in ('committed', 'rolled_back'):
        assert not [c for c in v.calls[len(calls):] if c[0] in ('start', 'stop')]
        assert v.renewals == renewals
    if expected == 'rolled_back':
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        assert v.receipts.current() == v.initial
    else:
        assert v.receipts.current().activation_generation == v.initial.activation_generation + 1
        assert v.receipts.current().home_endpoint == v.initial.home_endpoint
        assert v.receipts.current().ca_der_sha256 == v.initial.ca_der_sha256
    address = '192.168.1.40' if expected == 'rolled_back' else '192.168.1.41'
    assert v.loaded['headscale']['listen_addr'] == address + ':28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == address
    assert v.fence.read()['state'] == 'open'
    assert not pending.exists()


@pytest.mark.parametrize('retained', [False, True, 'terminal'])
@pytest.mark.parametrize('pending_name', ['home-refresh-txn.json', 'home-refresh-custody.json'])
@pytest.mark.parametrize('custody', ['mode', 'symlink', 'hardlink', 'oversized'])
def test_refresh_journal_pending_preserves_unsafe_custody(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, retained: bool | str, custody: str, pending_name: str) -> None:
    """Journal-temp exception keeps custody mandatory; repaired ownership recovers.

    Observable: exact retained inode/bytes, no address effect, then terminal old
    or new loaded generation after repair. Dropping any temp custody guard is
    the regression. Member-temp tests own another path and prefix contract.
    Only real test-owned files and the existing composition; no production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    if retained == 'terminal':
        assert v.refresh_call() == {'outcome': 'complete'}
        refresh._write_holder(v.io, dict(format='home-refresh-custody@1', owner='1' * 32,
            state='settled', record=refresh._holder_digest(v.io)), expected=None)
    elif retained:
        with monkeypatch.context() as fault:
            fault.setattr(refresh.HomeAddressRefresh, '_quiesce', lambda self: (_ for _ in ()).throw(Crash()))
            with pytest.raises(Crash): v.refresh_call()
    protected = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    journal = None if not retained else v.path(refresh.PATH).read_bytes()
    pending = v.path('/' + refresh.DIRECTORY + '/.' + pending_name + '.pending')
    foreign = v.root / 'foreign-journal-source'
    foreign.write_bytes(b'unrelated protected record')
    foreign.chmod(0o600)
    if custody == 'symlink': pending.symlink_to(foreign)
    elif custody == 'hardlink': os.link(foreign, pending)
    else:
        pending.write_bytes(b'x' * 65537 if custody == 'oversized' else b'partial')
        pending.chmod(0o644 if custody == 'mode' else 0o600)
    other = v.path('/' + refresh.DIRECTORY + '/.' + refresh.NAME + '.pending')
    paired = retained == 'terminal' and pending_name == 'home-refresh-custody.json'
    if paired: other.touch(mode=0o600)
    other_signature = refresh._signature(other.lstat()) if paired else None
    signature, data = refresh._signature(pending.lstat()), pending.read_bytes()
    calls = list(v.calls)
    with pytest.raises(Exception): v.refresh_call()
    if retained == 'terminal':
        for method in ('Disable', 'Enable'):
            with pytest.raises(Exception): v.lifecycle.capture(method, os.getuid())
    assert v.calls == calls
    status_before = staged_inventory(v.fixture)
    assert v.lifecycle.address_status(os.getuid()) == {'address': 'failed'}
    assert staged_inventory(v.fixture) == status_before and v.calls == calls
    if paired:
        assert refresh._signature(other.lstat()) == other_signature and other.read_bytes() == b''
    assert refresh._signature(pending.lstat()) == signature
    assert pending.read_bytes() == data and foreign.read_bytes() == b'unrelated protected record'
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == protected
    assert (None if not retained else v.path(refresh.PATH).read_bytes()) == journal
    if retained is True:
        with pytest.raises(Exception): v.fence.require_open()
    elif retained == 'terminal':
        v.fence.require_open()
    else:
        assert v.fence.read() is None
    pending.unlink()
    pending.touch(mode=0o600)
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    assert v.refresh_call() == {'outcome': 'rolled_back' if retained is True else 'complete'}
    address = '192.168.1.40' if retained is True else '192.168.1.41'
    assert v.loaded['headscale']['listen_addr'] == address + ':28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == address
    assert not pending.exists() and v.fence.read()['state'] == 'open'
    if paired: assert not other.exists()


@pytest.mark.parametrize('terminal', [False, True])
@pytest.mark.parametrize('pending', [False, True])
def test_refresh_missing_final_is_not_initial_intent(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, terminal: bool, pending: bool) -> None:
    """Expected fence excludes no-effects bootstrap when a final record is lost.

    Boundary: refuse with protected members, fence and pending bytes unchanged;
    restoring the authentic final record lets the same method finish. Removing
    the expected-fence check is the regression. No prior table loses the final
    journal independently of its pending file; faults are entirely test-side.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    if terminal:
        assert v.refresh_call() == {'outcome': 'complete'}
    else:
        with monkeypatch.context() as fault:
            fault.setattr(refresh.HomeAddressRefresh, '_quiesce', lambda self: (_ for _ in ()).throw(Crash()))
            with pytest.raises(Crash): v.refresh_call()
    path = v.path(refresh.PATH)
    original = path.read_bytes()
    path.rename(path.with_name('test-owned-retained-journal'))
    if terminal:
        # A later kernel address must not turn lost prior ownership into
        # permission for a fresh generation, even with the fence currently open.
        v.head.dial_ip = '192.168.1.42'
    temporary = path.with_name('.' + refresh.NAME + '.pending')
    if pending: temporary.touch(mode=0o600)
    protected = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    fence = v.fence.read()
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    with pytest.raises(Exception): v.refresh_call()
    assert not path.exists()
    assert v.fence.read() == fence
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == protected
    assert temporary.exists() == pending
    if pending: assert temporary.read_bytes() == b''
    path.with_name('test-owned-retained-journal').rename(path)
    assert path.read_bytes() == original
    if pending: temporary.unlink()
    if terminal: v.head.dial_ip = '192.168.1.41'
    assert v.refresh_call() == {'outcome': 'complete' if terminal else 'rolled_back'}
    assert v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('custody', ['mode', 'symlink', 'hardlink', 'foreign-content', 'oversized'])
def test_refresh_member_pending_refuses_foreign_custody(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, custody: str) -> None:
    """D5/U refuses foreign temps without deletion, then recovers after repair.

    Boundary = retained inode/bytes/mode and closed admission, followed by real
    rollback with restored authoritative custody. Regression = unconditional
    temp unlink. The IO-cut table owns only valid interrupted payloads. No
    test-only production seam; all bad objects are test-owned native files.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    member = '/etc/happyranch/sidecar.json'
    native_publish = refresh.HomeAddressRefresh._publish_member
    pending_paths = []
    foreign = v.root / 'foreign-pending-source'
    foreign.write_bytes(b'foreign untouched source')
    foreign.chmod(0o600)

    def interrupted(self: Any, path: str, *, new: bool) -> None:
        if path != member or not new:
            native_publish(self, path, new=new)
            return
        pending = v.path(path).with_name('.refresh-' + self.record['operation_id'] + '-sidecar.json')
        pending_paths.append(pending)
        if custody == 'symlink':
            pending.symlink_to(foreign)
        elif custody == 'hardlink':
            os.link(foreign, pending)
        else:
            pending.write_bytes(b'x' * 65537 if custody == 'oversized' else
                refresh._bytes(self.record['members'][path]['new']) if custody == 'mode' else b'foreign pending payload')
            pending.chmod(0o644 if custody == 'mode' else 0o640)
        raise Crash()

    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_publish_member', interrupted)
        with pytest.raises(Crash): v.refresh_call()
    pending = pending_paths[0]
    before = pending.lstat()
    data = pending.read_bytes()
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    with pytest.raises(refresh.RefreshRefused): v.refresh_call()
    assert refresh._signature(pending.lstat()) == refresh._signature(before)
    assert pending.read_bytes() == data and foreign.read_bytes() == b'foreign untouched source'
    assert v.fence.read()['state'] == 'closed'
    # Only the test repairs its synthetic drift. Production never adopts it.
    pending.unlink()
    record = refresh.read_record(v.io)
    pending.write_bytes(refresh._bytes(record['members'][member]['new'])[:17])
    pending.chmod(0o640)
    assert v.refresh_call() == {'outcome': 'rolled_back'}
    assert not {p for p in refresh.MEMBERS if v.path(p).read_bytes() != baseline[p]}
    assert not pending.exists() and v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('writer', ['journal', 'member'])
@pytest.mark.parametrize('cut', ['before-retire', 'after-retire', 'before-fsync', 'after-fsync'])
def test_refresh_pending_cleanup_second_failure(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, writer: str, cut: str) -> None:
    """U: a second failure in shared pending cleanup retains the original undo.

    Observe real pending names, closed admission, complete prior bytes/loaded
    state and original operation after recovery. Omitting terminal reopening
    strands an otherwise completed rollback. Existing member/journal IO tables
    interrupt publication once, not pending retirement during its recovery.
    One representative member owns this shared writer; no production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    replace, member_rename, unlink, sync = os.replace, v.io._rename_provision_entry, os.unlink, os.fsync
    write = refresh.HomeAddressRefresh._write_record
    active, first, second, retired = [], [], [], []
    pending_paths = []
    def record(self: Any) -> None:
        if self.record['phase'] == 'publishing': active.append(True)
        try:
            write(self)
        finally:
            active.clear()
    def replace_record(source: Any, target: Any, **kw: Any) -> None:
        if writer == 'journal' and active and source == '.' + refresh.NAME + '.pending' and not first:
            pending_paths.append(v.path(refresh.PATH).with_name(source))
            first.append(True)
            raise Crash()
        replace(source, target, **kw)
    def replace_member(parent: int, source: str, target: str, **kw: Any) -> None:
        if writer == 'member' and target == 'sidecar.json' and not first:
            pending_paths.append(v.path('/etc/happyranch/sidecar.json').with_name(source))
            first.append(True)
            raise Crash()
        member_rename(parent, source, target, **kw)
    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_write_record', record)
        fault.setattr(os, 'replace', replace_record)
        fault.setattr(v.io, '_rename_provision_entry', replace_member)
        with pytest.raises(Crash): v.refresh_call()
    assert first and len(pending_paths) == 1 and pending_paths[0].exists()
    pending = pending_paths[0]
    parent_identity = (pending.parent.stat().st_dev, pending.parent.stat().st_ino)
    original = refresh.read_record(v.io)
    assert original['phase'] not in ('committed', 'rolled_back')
    def fail() -> None:
        second.append(True)
        raise Crash()
    def retiring(path: Any, *args: Any, **kw: Any) -> None:
        selected = str(path) == pending.name
        if selected and cut == 'before-retire': fail()
        unlink(path, *args, **kw)
        if selected:
            retired.append(True)
            if cut == 'after-retire': fail()
    def syncing(fd: int) -> None:
        info = os.fstat(fd)
        selected = retired and (info.st_dev, info.st_ino) == parent_identity
        if selected and cut == 'before-fsync': fail()
        sync(fd)
        if selected and cut == 'after-fsync': fail()
    with monkeypatch.context() as fault:
        fault.setattr(os, 'unlink', retiring)
        fault.setattr(os, 'fsync', syncing)
        with pytest.raises(Crash): v.refresh_call()
    assert second, 'second pending-retirement cut was not reached'
    retained = refresh.read_record(v.io)
    assert retained['operation_id'] == original['operation_id']
    assert retained['phase'] not in ('committed', 'rolled_back')
    with pytest.raises(Exception): v.fence.require_open()
    v.receipts = HomeActivationStore(root=v.root, root_owner=v.io.root_owner)
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    assert v.refresh_call() == {'outcome': 'rolled_back'}, v.refresh_errors
    assert not pending.exists()
    assert refresh.read_record(v.io)['operation_id'] == original['operation_id']
    assert refresh.read_record(v.io)['phase'] == 'rolled_back'
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert v.loaded['headscale']['listen_addr'] == '192.168.1.40:28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == '192.168.1.40'
    assert v.receipts.current() == v.initial and v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('command', ['show', 'start', 'foreign', 'input', 'other-tool'])
def test_refresh_settlement_runner_stays_read_only(monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path, command: str) -> None:
    """Only fixed owned-unit reads can outlive the original effect budget.

    Observable: the fixed entry's actual runner admits show and refuses writes,
    foreign units/tools and input before any native invocation. Regression: drop
    the read-only argv guard. Holder tests substitute systemd observations and
    cannot detect an effect-capable post-deadline runner. No production seam:
    existing holder/native boundaries alone are substituted, no real host call.
    """
    from runtime.remote_access import home_address_refresh as refresh
    from runtime.remote_access import home_activation_backend as h
    import io
    now, calls = time.monotonic(), []
    descriptor = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    def native(argv: list[str], **kw: Any) -> tuple[int, str]:
        calls.append((argv, kw))
        return 0, 'Job=\n'
    def holder(installer: Any, deadline: float, dispatch: Any) -> int:
        installer._home_refresh_read_only = True
        installer._home_refresh_custody_fd = descriptor
        monkeypatch.setattr(h.time, 'monotonic', lambda: now+2)
        name = 'happyranch-connector.service'
        argv = ['systemctl', 'show', name, '--property=Job']
        kwargs = {}
        if command == 'start': argv = ['systemctl', 'start', name]
        if command == 'foreign': argv[2] = 'foreign.service'
        if command == 'input': kwargs['input_bytes'] = b'synthetic'
        if command == 'other-tool': argv = ['synthetic-tool', 'show', name]
        if command == 'show':
            assert installer._run(argv, **kwargs) == (0, 'Job=\n')
            assert len(calls) == 1 and calls[0][1]['custody_fd'] == descriptor
            assert calls[0][1]['deadline'] == now+7
        else:
            with pytest.raises(h.ActivationRefused): installer._run(argv, **kwargs)
            assert not calls
        return 0
    monkeypatch.setattr(refresh, 'hold_refresh', holder)
    monkeypatch.setattr(refresh, 'run_native', native)
    monkeypatch.setattr(h.os, 'geteuid', lambda: 0)
    monkeypatch.setattr(sys, 'argv', ['home_activation_backend.py'])
    request = dict(method='RefreshHomeAddress', uid=1000, step='refresh',
                   expected=json.dumps([1, 2, 0, 'synthetic']), deadline=now+1)
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode())))
    try: assert h.helper_main() == 0
    finally: os.close(descriptor)


@pytest.mark.parametrize('rollback', [False, True])
def test_refresh_borrows_outer_lock(refresh_composition: Any, monkeypatch: pytest.MonkeyPatch,
                                  rollback: bool) -> None:
    """The producer borrows the holder's flock through forward and compensation.

    Observable: a distinct owner cannot lock until the holder closes, including
    after terminal return. Regression: reacquire another description or explicitly
    unlock the borrowed descriptor. Existing complete/rollback cases own member
    content and serving state but acquire their own flock. No production seam:
    supply the descriptor exactly as the fixed holder does in production.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    verify = refresh.HomeAddressRefresh._verify
    def fail(self: Any, receipt: Any, *, old: bool) -> None:
        if not old: raise OSError('synthetic forward recheck failure')
        verify(self, receipt, old=old)
    if rollback: monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', fail)
    probe = os.open(v.path('/var/lib/happyranch-remote-access'), os.O_RDONLY | os.O_DIRECTORY)
    try:
        with v.transactions.locked() as directory:
            v.io._home_refresh_outer_fd = v.io._home_refresh_custody_fd = directory
            try:
                assert v.refresh_call() == dict(outcome='rolled_back' if rollback else 'complete')
                with pytest.raises(BlockingIOError):
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                v.io._home_refresh_outer_fd = v.io._home_refresh_custody_fd = None
        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert v.fence.read()['state'] == 'open'
    finally:
        os.close(probe)


@pytest.mark.parametrize('unit', [
    'happyranch-headscale.service', 'happyranch-managed.target', 'happyranch-connector.service',
    'happyranch-tsnet-sidecar.service', 'happyranch-release-verifier.socket',
    'happyranch-release-verifier.service'])
@pytest.mark.parametrize('cut', ['stop-before', 'stop-lost-reply', 'start-failed', 'rollback-start-failed'])
def test_refresh_owned_unit_failure_recovers_prior_generation(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, unit: str, cut: str) -> None:
    """D3/D7/U: each owned unit's settled failure can reach verified rollback.

    Observe independently loaded prior bindings, exact members and closed
    admission until same-method recovery. A failed job with zero processes is
    distinct from the existing pending-job/live-process table: refusing its
    positive quiescence forever prevents recovery. No production test seam.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    # Include the socket-activated service in the captured active graph.
    v.states[unit] = 'active'
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    native_run, native_properties = v.io.manager._run, v.io.manager.show_properties
    verify = refresh.HomeAddressRefresh._verify
    reached, failed_observations, checked = [], [], []
    def run(args: list[str], **kw: Any) -> tuple[int, str]:
        verb, name = args[1:3]
        record = refresh.read_record(v.io)
        undo = record is not None and record['phase'] == 'rollback'
        selected_stop = name == unit and verb == 'stop' and cut.startswith('stop-')
        dependency = name == 'happyranch-managed.target' and unit in (
            'happyranch-connector.service', 'happyranch-tsnet-sidecar.service',
            'happyranch-release-verifier.socket')
        selected_start = verb == 'start' and (name == unit or dependency) and cut.endswith('start-failed')
        selected = not reached and (selected_stop or selected_start and undo == (cut == 'rollback-start-failed'))
        if selected and cut == 'stop-before':
            reached.append(True)
            raise OSError('owned stop refused before effect')
        result = native_run(args, **kw)
        if selected:
            reached.append(True)
            if selected_start:
                v.states[unit] = 'failed'
                return 1, ''  # PID-1 finished the job, but the unit failed.
            raise OSError('owned stop reply lost after effect')
        return result
    def properties(name: str, keys: tuple[str, ...]) -> dict:
        props = native_properties(name, keys)
        if name == unit and props.get('ActiveState') == 'failed':
            assert props['SubState'] == 'failed' and props['Job'] == ''
            assert props.get('MainPID', '0') == props.get('ControlPID', '0') == '0'
            assert props.get('ControlGroup', '') == ''
            failed_observations.append(True)
        return props
    def checking(self: Any, receipt: Any, *, old: bool) -> None:
        if cut == 'rollback-start-failed' and not old:
            checked.append(True)
            raise OSError('forward recheck starts compensation')
        verify(self, receipt, old=old)
    monkeypatch.setattr(v.io.manager, '_run', run)
    monkeypatch.setattr(v.io.manager, 'show_properties', properties)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', checking)
    def invoke() -> dict:
        return v.lifecycle.dispatch('RefreshHomeAddress', os.getuid(), 'refresh',
            v.lifecycle.capture('RefreshHomeAddress', os.getuid()),
            deadline=time.monotonic() + 2, before_commit=lambda: None)
    first = invoke()
    assert reached, 'selected owned-unit boundary was not reached'
    if cut == 'rollback-start-failed':
        assert checked and first == {'outcome': 'uncertain'}
        retained = refresh.read_record(v.io)
        assert retained['phase'] == 'rollback' and v.fence.read()['state'] == 'closed'
        v.lifecycle = h.HelperLifecycleBackend(v.io)
        assert invoke() == {'outcome': 'rolled_back'}, v.refresh_errors
        assert refresh.read_record(v.io)['operation_id'] == retained['operation_id']
    else:
        assert first == {'outcome': 'rolled_back'}, v.refresh_errors
    assert bool(failed_observations) == cut.endswith('start-failed')
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert v.loaded['headscale']['listen_addr'] == '192.168.1.40:28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == '192.168.1.40'
    assert v.receipts.current() == v.initial and v.fence.read()['state'] == 'open'
    assert v.states[unit] == 'active'


@pytest.mark.parametrize('pending_property', ['Job', 'MainPID', 'ControlPID', 'ControlGroup'])
def test_refresh_rollback_waits_for_owned_job(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pending_property: str) -> None:
    """R7-W/U: a returned client cannot authorize restore over live unit work.

    Observable: no prior-member restore/start/open until the exact unit's job,
    process and cgroup have settled, backed by a positively waited harmless
    process. Regression: omit _settle_unit or inspect ActiveState alone. The
    ordinary-error table has no job outliving its client. No production seam;
    only existing native systemd observations/effects are substituted here.
    """
    from runtime.remote_access import home_address_refresh as refresh
    v = refresh_composition
    gate, ready, effect = (tmp_path / name for name in ('job-gate', 'job-ready', 'job-effect'))
    jobs, restored, started, results, errors = [], [], [], [], []
    observed = threading.Event()
    name = 'happyranch-connector.service'
    values = dict(Job='73 /org/freedesktop/systemd1/job/73', MainPID='12345',
                  ControlPID='12346', ControlGroup='/system.slice/happyranch-connector.service')
    native_properties = v.io.manager.show_properties
    native_publish = refresh.HomeAddressRefresh._publish_member
    native_restart = refresh.HomeAddressRefresh._restart

    def properties(unit: str, keys: tuple[str, ...]) -> dict:
        props = native_properties(unit, keys)
        if unit == name and jobs and pending_property in keys:
            if jobs[0].poll() is None:
                props[pending_property] = values[pending_property]
                observed.set()
            else:
                assert jobs[0].wait() == 0 and effect.read_text() == 'native job finished'
        return props

    def interrupted(self: Any) -> None:
        child = ('import fcntl,pathlib; '
            f'pathlib.Path({str(ready)!r}).write_text("ready"); '
            f'gate=open({str(gate)!r},"w"); fcntl.lockf(gate,fcntl.LOCK_EX); '
            f'pathlib.Path({str(effect)!r}).write_text("native job finished")')
        jobs.append(subprocess.Popen([sys.executable, '-I', '-c', child],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        until = time.monotonic() + 2
        while not ready.exists():
            assert time.monotonic() < until, 'harmless pending job did not start'
            time.sleep(.005)
        raise OSError('systemctl reply lost with exact unit job still pending')

    def publish(self: Any, *args: Any, **kwargs: Any) -> None:
        restored.append(True)
        native_publish(self, *args, **kwargs)

    def restart(self: Any) -> None:
        started.append(True)
        native_restart(self)

    def invoke() -> None:
        try:
            results.append(v.refresh_call())
        except BaseException as error:
            errors.append(type(error).__name__)

    monkeypatch.setattr(v.io.manager, 'show_properties', properties)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_renew', interrupted)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_publish_member', publish)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_restart', restart)
    thread = threading.Thread(target=invoke)
    try:
        with gate.open('w') as lock:
            fcntl.lockf(lock, fcntl.LOCK_EX)
            thread.start()
            assert observed.wait(3), 'rollback never reached pending exact-unit observation'
            time.sleep(.1)  # Allow an omitted guard to reach the forbidden restore.
            assert not restored and not started, 'restored or started before owned-unit settlement'
            assert v.fence.read()['state'] == 'closed'
            fcntl.lockf(lock, fcntl.LOCK_UN)
        thread.join(5)
        assert not thread.is_alive() and not errors
        assert results == [{'outcome': 'rolled_back'}]
        assert jobs[0].wait(timeout=1) == 0
        assert restored and started and effect.read_text() == 'native job finished'
        assert v.receipts.current() == v.initial and v.fence.read()['state'] == 'open'
    finally:
        for job in jobs:
            if job.poll() is None:
                job.kill()
            job.wait()
        if thread.ident is not None:
            thread.join(5)
            assert not thread.is_alive(), 'refresh test worker did not settle'


@pytest.mark.parametrize('phase,admission,kernel', [
    ('committed', admission, kernel) for admission in ('open', 'closed')
    for kernel in ('prior', 'third', 'interface')
] + [('rolled_back', 'closed', kernel) for kernel in ('attempted', 'third', 'interface')]
  + [('rolled_back', 'open', kernel) for kernel in ('prior', 'third', 'interface')])
def test_refresh_terminal_selection_matrix(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, phase: str, admission: str, kernel: str) -> None:
    """Terminal recovery uses current receipt, admission and host selection.

    Boundary: same-call outcome, complete disk/loaded generation, strict fence
    and zero native/renewal replay. Full-tuple matching strands closed recovery
    after interface renumbering; unconditional terminal recovery blocks a later
    deliberate changed-address operation. The fence IO table keeps the attempted
    selection except restored-prior rollback; these are its missing branches.
    Only existing native/IO fixture seams; no production test hook.
    """
    from dataclasses import replace
    from runtime.remote_access import headscale_service, home_address_refresh as refresh
    v = refresh_composition
    publish, verify = refresh.HomeAddressRefresh._fence, refresh.HomeAddressRefresh._verify

    def publishing(self: Any, *, opening: bool, receipt: Any) -> None:
        if opening and self.record['phase'] == phase:
            if admission == 'open': publish(self, opening=opening, receipt=receipt)
            raise Crash()
        publish(self, opening=opening, receipt=receipt)

    def verifying(self: Any, receipt: Any, *, old: bool) -> None:
        if phase == 'rolled_back' and not old:
            raise OSError('synthetic forward refusal before terminal rollback')
        verify(self, receipt, old=old)

    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_fence', publishing)
        fault.setattr(refresh.HomeAddressRefresh, '_verify', verifying)
        with pytest.raises(Crash): v.refresh_call()
    record, receipt = refresh.read_record(v.io), v.receipts.current()
    assert record['phase'] == phase and v.fence.read()['state'] == admission
    members = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    calls, renewals = list(v.calls), list(v.renewals)
    v.head.dial_ip = {'prior': '192.168.1.40', 'attempted': '192.168.1.41',
                      'third': '192.168.1.42', 'interface': receipt.dial_ip}[kernel]
    if kernel == 'interface':
        interfaces, routes = headscale_service.collect_lan_inventory()
        monkeypatch.setattr(headscale_service, 'collect_lan_inventory', lambda: (
            tuple(replace(i, index=i.index + 10) for i in interfaces),
            tuple(replace(r, interface_index=r.interface_index + 10) for r in routes)))
    refresh._write_holder(v.io, dict(format='home-refresh-custody@1', owner='1' * 32,
        state='settled', record=refresh._holder_digest(v.io)), expected=None)
    before = staged_inventory(v.fixture)
    assert v.lifecycle.address_status(os.getuid()) == {'address': 'uncertain' if admission == 'closed'
        else 'current' if v.head.dial_ip == receipt.dial_ip else 'changed'}
    assert staged_inventory(v.fixture) == before and v.calls == calls and v.renewals == renewals
    unchanged = admission == 'open' and v.head.dial_ip == receipt.dial_ip
    recovery = admission == 'closed' and (phase == 'rolled_back' or kernel == 'interface')
    if unchanged:
        with pytest.raises(refresh.RefreshRefused): v.refresh_call()
    else:
        expected = 'rolled_back' if recovery and phase == 'rolled_back' else 'complete'
        assert v.refresh_call() == {'outcome': expected}, v.refresh_errors
    final, current = refresh.read_record(v.io), v.receipts.current()
    if unchanged or recovery:
        assert final == record and current == receipt
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == members
        assert v.calls == calls and v.renewals == renewals, 'terminal recovery replayed effects'
    else:
        assert final['operation_id'] != record['operation_id'] and final['phase'] == 'committed'
        assert current.activation_generation == receipt.activation_generation + 1
        assert current.operation_id == receipt.operation_id
        assert current.dial_ip == v.head.dial_ip
    assert current.home_endpoint == receipt.home_endpoint and current.ca_der_sha256 == receipt.ca_der_sha256
    assert v.loaded['headscale']['listen_addr'] == current.dial_ip + ':28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == current.dial_ip
    assert v.fence.read()['state'] == 'open'


@pytest.mark.parametrize('stage,member,cut', [
    (stage, member, cut)
    for stage, member in [('initial-close', 'marker')] + [
        (stage, 'record') for stage in ('initial-close', 'final-close', 'committed-open',
                                       'rollback-close', 'rolled-back-open')]
    for cut in ('create', 'chown', 'partial-write', 'before-file-fsync', 'file-fsync',
                'before-rename', 'after-rename', 'before-directory-fsync', 'directory-fsync')
] + [('initial-close', 'directory', cut) for cut in ('mkdir', 'chown', 'file-fsync', 'directory-fsync')]
  + [('rolled-back-open', 'record', 'after-rename-new-failure')])
def test_refresh_fence_cut_recovers_terminal_generation(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, stage: str, member: str, cut: str) -> None:
    """D1/D9/U: concrete fence publication never chooses the recovery target.

    Boundary: fresh-reader admission, loaded old/new configs, protected complete
    generation, durable terminal decision and irreversible old-invite refusal.
    Regression: omit terminal reopen or refuse a retained partial fence write.
    Method-level failures and journal/member cuts do not interrupt these files.
    Only existing test-side filesystem/native seams; no production seam.
    """
    from runtime.remote_access import home_address_refresh as refresh, home_refresh_fence as fence
    from runtime.remote_access.home_activation import HomeActivationStore
    from runtime.remote_access.invite_v2 import decode
    from copy import deepcopy
    v = refresh_composition
    retry_failure = cut.endswith('-new-failure')
    cut = cut.removesuffix('-new-failure')
    old_invite = v.invites.dispatch('IssueInvite', os.getuid(), 'issue', v.invites.capture(os.getuid()),
        deadline=time.monotonic() + 60, before_commit=lambda: None)
    assert old_invite['result'] == 'complete'
    details = decode(old_invite['invite'], now=int(v.invite_clock().timestamp()))
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    devices, windows = deepcopy(v.trust.load().devices), deepcopy(v.invite_records.windows)
    directory = v.root / fence.DIRECTORY
    leaf = fence.MARKER if member == 'marker' else fence.RECORD
    pending = (directory.parent if member == 'marker' else directory) / ('.' + leaf + '.pending')
    publish, verify = refresh.HomeAddressRefresh._fence, refresh.HomeAddressRefresh._verify
    opened, fdopen, chown, sync, rename, mkdir = os.open, os.fdopen, os.fchown, os.fsync, os.replace, os.mkdir
    active, reached, renamed, descriptors = [], [], [], set()
    directory_identity = []

    def fail() -> None:
        reached.append(True)
        raise Crash()

    def identity(fd: int) -> tuple[int, int]:
        info = os.fstat(fd)
        return info.st_dev, info.st_ino

    def publishing(self: Any, *, opening: bool, receipt: Any) -> None:
        phase = self.record['phase']
        selected = ((stage == 'initial-close' and not opening and phase == 'owned') or
            (stage in ('final-close', 'rollback-close') and not opening and phase == 'verifying') or
            (stage == 'committed-open' and opening and phase == 'committed') or
            (stage == 'rolled-back-open' and opening and phase == 'rolled_back'))
        if selected and not reached:
            active.append(True)
            try:
                publish(self, opening=opening, receipt=receipt)
            finally:
                active.pop()
        else:
            publish(self, opening=opening, receipt=receipt)

    def opening(path: Any, flags: int, *args: Any, **kw: Any) -> int:
        fd = opened(path, flags, *args, **kw)
        if active and member != 'directory' and str(path) == pending.name and flags & os.O_CREAT:
            descriptors.add(fd)
            if cut == 'create':
                os.close(fd)
                fail()
        return fd

    def making(path: Any, *args: Any, **kw: Any) -> None:
        mkdir(path, *args, **kw)
        if active and member == 'directory' and path == 'home-refresh':
            info = os.stat(path, dir_fd=kw['dir_fd'], follow_symlinks=False)
            directory_identity.append((info.st_dev, info.st_ino))
            if cut == 'mkdir': fail()

    def chowning(fd: int, uid: int, gid: int) -> None:
        chown(fd, uid, gid)
        if active and cut == 'chown' and (fd in descriptors or identity(fd) in directory_identity):
            fail()

    class PartialWrite:
        def __init__(self, stream: Any) -> None: self.stream = stream
        def __enter__(self) -> Any: return self
        def __exit__(self, *args: Any) -> None: self.stream.close()
        def write(self, data: bytes) -> None:
            self.stream.write(data[:max(1, len(data) // 2)])
            self.stream.flush()
            fail()

    def opening_stream(fd: int, *args: Any, **kw: Any) -> Any:
        stream = fdopen(fd, *args, **kw)
        return PartialWrite(stream) if active and fd in descriptors and cut == 'partial-write' else stream

    def syncing(fd: int) -> None:
        info = os.fstat(fd)
        file = stat.S_ISREG(info.st_mode) and fd in descriptors
        parent = stat.S_ISDIR(info.st_mode) and renamed
        if member == 'directory':
            file = identity(fd) in directory_identity
            parent = bool(directory_identity) and stat.S_ISDIR(info.st_mode) and not file
        if active and (cut == 'before-file-fsync' and file or cut == 'before-directory-fsync' and parent):
            fail()
        sync(fd)
        if active and (cut == 'file-fsync' and file or cut == 'directory-fsync' and parent):
            fail()

    def renaming(source: Any, destination: Any, **kw: Any) -> None:
        selected = active and member != 'directory' and source == pending.name and destination == leaf
        if selected and cut == 'before-rename': fail()
        rename(source, destination, **kw)
        if selected:
            renamed.append(True)
            if cut == 'after-rename': fail()

    def verifying(self: Any, receipt: Any, *, old: bool) -> None:
        if stage in ('rollback-close', 'rolled-back-open') and not old:
            raise OSError('synthetic forward recheck refusal')
        verify(self, receipt, old=old)

    with monkeypatch.context() as fault:
        fault.setattr(refresh.HomeAddressRefresh, '_fence', publishing)
        fault.setattr(refresh.HomeAddressRefresh, '_verify', verifying)
        for name, replacement in (('open', opening), ('mkdir', making), ('fchown', chowning),
                ('fdopen', opening_stream), ('fsync', syncing), ('replace', renaming)):
            fault.setattr(os, name, replacement)
        with pytest.raises(Crash): v.refresh_call()
    assert reached, 'fence IO cut was not reached'
    record = refresh.read_record(v.io)
    terminal_open = stage in ('committed-open', 'rolled-back-open') and bool(renamed)
    _settled_address_readonly(v, ('current' if record['phase'] == 'committed' else 'changed')
        if terminal_open else 'uncertain', monkeypatch)
    fresh_reader = lambda: fence.CeremonyFence(root=v.root, root_owner=v.io.root_owner)
    if terminal_open:
        fresh_reader().require_open()
    else:
        with pytest.raises(fence.FenceRefused): fresh_reader().require_open()
    new_attempt = record['phase'] == 'rolled_back' and terminal_open
    if record['phase'] == 'rolled_back' and not terminal_open:
        # Recovery precedes changed-address admission when the prior LAN returns.
        v.head.dial_ip = v.initial.dial_ip
    if new_attempt:
        # Durable rollback + strict OPEN is the completed recovery boundary.
        # The next independently authorized invocation owns a fresh operation.
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        assert v.receipts.current() == v.initial
        assert v.loaded['headscale']['listen_addr'] == '192.168.1.40:28443'
        assert v.loaded['sidecar']['control_tls']['dial_ip'] == '192.168.1.40'
    expected = 'complete' if record['phase'] == 'committed' or new_attempt and not retry_failure else 'rolled_back'
    calls, renewals = list(v.calls), list(v.renewals)
    v.receipts = HomeActivationStore(root=v.root, root_owner=v.io.root_owner)
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    begun, undone, failed = [], [], []
    begin, rollback = refresh.HomeAddressRefresh._begin, refresh.HomeAddressRefresh._rollback
    def beginning(self: Any, *args: Any) -> None:
        begin(self, *args)
        begun.append(self.record['operation_id'])
    def undoing(self: Any) -> None:
        undone.append(self.record['operation_id'])
        rollback(self)
    def retry_verifying(self: Any, receipt: Any, *, old: bool) -> None:
        if retry_failure and not old and not failed:
            failed.append(self.record['operation_id'])
            raise OSError('new attempt recheck failure')
        verify(self, receipt, old=old)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_begin', beginning)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_rollback', undoing)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', retry_verifying)
    assert v.refresh_call() == {'outcome': expected}, v.refresh_errors
    final = refresh.read_record(v.io)
    effects = [c for c in v.calls[len(calls):] if c[0] in ('start', 'stop')]
    if new_attempt:
        assert begun == [final['operation_id']] and final['operation_id'] != record['operation_id']
        assert undone == ([final['operation_id']] if retry_failure else [])
        assert failed == ([final['operation_id']] if retry_failure else [])
        # One forward set; failed fresh work has exactly one compensation set.
        stops = [c[1] for c in effects if c[0] == 'stop']
        starts = [c[1] for c in effects if c[0] == 'start']
        active = [name for name in reversed(refresh._UNITS) if record['units'][name] == 'active']
        assert stops == active * (2 if retry_failure else 1)
        assert starts == ['happyranch-headscale.service', 'happyranch-managed.target'] * (2 if retry_failure else 1)
    else:
        assert final['operation_id'] == record['operation_id'] and not begun
    assert final['phase'] == ('committed' if expected == 'complete' else 'rolled_back')
    if record['phase'] in ('committed', 'rolled_back') and not new_attempt:
        assert not effects and not undone
        assert v.renewals == renewals
    if expected == 'rolled_back':
        assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
        assert v.receipts.current() == v.initial
    else:
        assert v.receipts.current().activation_generation == v.initial.activation_generation + 1
        assert v.receipts.current().home_endpoint == v.initial.home_endpoint
        assert v.receipts.current().ca_der_sha256 == v.initial.ca_der_sha256
    address = '192.168.1.41' if expected == 'complete' else '192.168.1.40'
    assert v.loaded['headscale']['listen_addr'] == address + ':28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == address
    assert fresh_reader().read() == dict(format='home-refresh-admission@1', operation_id=final['operation_id'],
        generation=v.receipts.current().activation_generation, state='open')
    assert not pending.exists()
    assert not (directory.parent / ('.' + fence.MARKER + '.pending')).exists()
    assert not (directory / ('.' + fence.RECORD + '.pending')).exists()
    assert v.trust.load().devices == devices and v.invite_records.windows == windows
    assert v.trust.load().invite_record is None
    assert v.manager.redeem(details.pair_secret, 'old-node', v.initial.control_plane_id, v.invite_clock()) is None


@pytest.mark.parametrize('member', ['marker', 'record'])
@pytest.mark.parametrize('cut', ['before-retire', 'after-retire', 'before-fsync', 'after-fsync'])
def test_refresh_fence_pending_second_failure_stays_closed(refresh_composition: Any,
        monkeypatch: pytest.MonkeyPatch, member: str, cut: str) -> None:
    """U: interrupted cleanup cannot turn expected admission into legacy absence.

    Boundary: a newly constructed service reader denies after both interruptions;
    same-method recovery cancels the old invite and restores the loaded prior
    generation. Regression: unlink the sole expectation before replacing it.
    The publication-cut table interrupts the first write, not its cleanup retry.
    No production seam or test-side compensation.
    """
    from runtime.remote_access import home_address_refresh as refresh, home_refresh_fence as fence
    from runtime.remote_access.home_activation import HomeActivationStore
    from runtime.remote_access.invite_v2 import decode
    v = refresh_composition
    issued = v.invites.dispatch('IssueInvite', os.getuid(), 'issue', v.invites.capture(os.getuid()),
        deadline=time.monotonic() + 60, before_commit=lambda: None)
    assert issued['result'] == 'complete'
    old = decode(issued['invite'], now=int(v.invite_clock().timestamp()))
    baseline = {p: v.path(p).read_bytes() for p in refresh.MEMBERS}
    directory = v.root / fence.DIRECTORY
    leaf = fence.MARKER if member == 'marker' else fence.RECORD
    parent = directory.parent if member == 'marker' else directory
    pending = parent / ('.' + leaf + '.pending')
    rename, unlink, sync = os.replace, os.unlink, os.fsync
    first, second, removed = [], [], []

    def first_cut(source: Any, target: Any, **kw: Any) -> None:
        if source == pending.name and target == leaf and not first:
            first.append(True)
            raise Crash()
        rename(source, target, **kw)

    with monkeypatch.context() as fault:
        fault.setattr(os, 'replace', first_cut)
        with pytest.raises(Crash): v.refresh_call()
    assert first and pending.exists()
    original = refresh.read_record(v.io)
    pending_bytes = pending.read_bytes()

    def fail() -> None:
        second.append(True)
        raise Crash()

    def unlinking(path: Any, *args: Any, **kw: Any) -> None:
        selected = str(path) == pending.name
        if selected and cut == 'before-retire': fail()
        unlink(path, *args, **kw)
        if selected:
            removed.append(True)
            if cut == 'after-retire': fail()

    def replacing(source: Any, target: Any, **kw: Any) -> None:
        selected = source == pending.name and target == leaf
        if selected and cut == 'before-retire': fail()
        rename(source, target, **kw)
        if selected:
            removed.append(True)
            if cut == 'after-retire': fail()

    def syncing(fd: int) -> None:
        info, expected = os.fstat(fd), parent.stat()
        selected = removed and (info.st_dev, info.st_ino) == (expected.st_dev, expected.st_ino)
        if selected and cut == 'before-fsync': fail()
        sync(fd)
        if selected and cut == 'after-fsync': fail()

    with monkeypatch.context() as fault:
        fault.setattr(os, 'unlink', unlinking)
        fault.setattr(os, 'replace', replacing)
        fault.setattr(os, 'fsync', syncing)
        with pytest.raises(Crash): v.refresh_call()
    assert second, 'pending cleanup second failure was not reached'
    with pytest.raises(fence.FenceRefused):
        fence.CeremonyFence(root=v.root, root_owner=v.io.root_owner).require_open()
    retained = refresh.read_record(v.io)
    assert retained['operation_id'] == original['operation_id'] and retained['phase'] not in ('committed', 'rolled_back')
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    if not removed: assert pending.read_bytes() == pending_bytes
    v.receipts = HomeActivationStore(root=v.root, root_owner=v.io.root_owner)
    v.lifecycle = h.HelperLifecycleBackend(v.io)
    assert v.refresh_call() == {'outcome': 'rolled_back'}
    assert refresh.read_record(v.io)['operation_id'] == original['operation_id']
    assert refresh.read_record(v.io)['phase'] == 'rolled_back'
    assert {p: v.path(p).read_bytes() for p in refresh.MEMBERS} == baseline
    assert v.receipts.current() == v.initial
    assert v.loaded['headscale']['listen_addr'] == '192.168.1.40:28443'
    assert v.loaded['sidecar']['control_tls']['dial_ip'] == '192.168.1.40'
    fence.CeremonyFence(root=v.root, root_owner=v.io.root_owner).require_open()
    assert not pending.exists() and v.trust.load().invite_record is None
    assert v.manager.redeem(old.pair_secret, 'old-node', v.initial.control_plane_id, v.invite_clock()) is None


@pytest.mark.parametrize('case', ['legacy', 'open', 'closed', 'missing-record', 'missing-directory',
    'corrupt-record', 'record-mode', 'record-link', 'pending-record', 'missing-marker',
    'corrupt-marker', 'marker-mode', 'pending-marker', 'directory-mode', 'directory-symlink',
    'record-symlink', 'marker-symlink', 'marker-link', 'record-oversized', 'marker-oversized',
    'record-unreadable', 'record-duplicate', 'record-extra', 'record-boolean-generation'])
def test_refresh_fence_survives_reader_restart(composition: Any, case: str) -> None:
    """R6/R7: new service reader fails closed from durable expectation/custody.

    Observable: ceremony admission after reconstructing the reader. Regression:
    directory-only expectation forgets a missing directory across restart, or
    missing/corrupt/unsafe records are interpreted as open. Negative inputs
    start otherwise open so the closed-state check cannot mask lost custody
    validation. Existing pairing cases do not own service-readable filesystem
    custody. No production seam.
    """
    from runtime.remote_access import home_refresh_fence as fence
    v = composition
    v.path('/etc/happyranch').mkdir(mode=0o755)
    def reader() -> Any:
        return fence.CeremonyFence(root=v.root, root_owner=v.io.root_owner)
    if case == 'legacy':
        reader().require_open()
        assert reader().read() is None
        return
    fence.publish(v.io, operation_id='a' * 32, generation=7, state='closed' if case == 'closed' else 'open')
    directory = v.root / fence.DIRECTORY
    record, marker = directory / fence.RECORD, directory.parent / fence.MARKER
    assert marker.stat().st_mode & 0o777 == 0o644
    if case == 'missing-record': record.unlink()
    if case == 'missing-directory': directory.rename(v.root / 'retained-refresh-directory')
    if case == 'corrupt-record': record.write_bytes(b'{}')
    if case == 'record-mode': record.chmod(0o666)
    if case == 'record-link': os.link(record, directory / 'foreign-link')
    if case == 'pending-record': put(directory / ('.' + fence.RECORD + '.pending'), b'partial', 0o644)
    if case == 'missing-marker': marker.unlink()
    if case == 'corrupt-marker': marker.write_bytes(b'not-required')
    if case == 'marker-mode': marker.chmod(0o666)
    if case == 'pending-marker': put(marker.parent / ('.' + fence.MARKER + '.pending'), b'partial', 0o644)
    if case == 'directory-mode': directory.chmod(0o775)
    if case == 'directory-symlink':
        directory.rename(v.root / 'retained-refresh-directory')
        directory.symlink_to(v.root / 'retained-refresh-directory', target_is_directory=True)
    if case in ('record-symlink', 'marker-symlink'):
        path = record if case == 'record-symlink' else marker
        retained = path.with_name('retained-' + path.name)
        path.rename(retained)
        path.symlink_to(retained)
    if case == 'marker-link': os.link(marker, marker.parent / 'foreign-marker-link')
    if case == 'record-oversized': record.write_bytes(record.read_bytes() + b' ' * 1025)
    if case == 'marker-oversized': marker.write_bytes(marker.read_bytes() + b' ' * 1025)
    if case == 'record-unreadable': record.chmod(0o000)
    if case == 'record-duplicate':
        record.write_bytes(record.read_bytes().replace(b'"state":"open"', b'"state":"closed","state":"open"'))
    if case in ('record-extra', 'record-boolean-generation'):
        value = json.loads(record.read_bytes())
        if case == 'record-extra': value['extra'] = 'unrecognized'
        else: value['generation'] = True
        record.write_text(json.dumps(value))
    if case == 'open':
        reader().require_open()
        assert reader().read() == dict(format='home-refresh-admission@1', operation_id='a' * 32,
                                      generation=7, state='open')
    else:
        with pytest.raises(fence.FenceRefused):
            reader().require_open()


@pytest.mark.parametrize('cut', ['add', 'remove', 'undo-add', 'undo-remove', 'worker', 'marker', 'pending'])
def test_refresh_displaced_before_effect(refresh_composition: Any, monkeypatch: pytest.MonkeyPatch,
                                         cut: str) -> None:
    from copy import deepcopy
    from runtime.remote_access import headscale_service, home_address_refresh as refresh, home_audit
    from runtime.remote_access import home_refresh_fence as fence, source_record as source
    from runtime.remote_access.home_headscale import LANInterface, LANDefaultRoute
    from scripts.test_home_firewall import NativeUFW

    v = refresh_composition
    directory = v.root / source.STATE
    old = directory.with_name('retired')
    marker = v.root / 'etc/happyranch' / fence.MARKER
    admission = v.root / fence.DIRECTORY / fence.RECORD
    pending = admission.with_name('.' + fence.RECORD + '.pending')
    retired = source.Intent(os.getuid(), '1'*32, 123, 321, 815, '2'*32, 1, '3'*32,
                            '4'*32, '5'*32, '6'*32, 'abandoned')
    pair = dict(zip(source.MEMBERS, (retired.encode(), retired.anchor())))
    for name, data in pair.items():
        (directory / name).write_bytes(data)
        (directory / name).chmod(0o600)
    native = NativeUFW(v, monkeypatch)
    if cut in ('marker', 'pending'):
        audit = home_audit.HomeAudit(directory / 'home-audit.jsonl', uid=os.getuid(), gid=os.getgid())
        audit.intent(home_audit.Event.REFRESH, intent_id='intent-1', operation_id='op-1')
    snapshot = {}

    def evidence() -> dict:
        paths = (marker, marker.with_name('.' + fence.MARKER + '.pending'), admission, pending,
                 directory / 'home-refresh-txn.json', directory / 'home-audit.jsonl')
        return {p: (p.stat().st_ino, p.read_bytes()) for p in paths if p.exists()}

    def displace() -> None:
        assert not old.exists()
        directory.rename(old)
        directory.mkdir(mode=0o700)
        for name, data in pair.items():
            (directory / name).write_bytes(data)
            (directory / name).chmod(0o600)
        for name in ('home-refresh-txn.json', 'home-audit.jsonl'):
            (old / name).rename(directory / name)
        fd = os.open(directory.parent, os.O_DIRECTORY)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        snapshot.update(commands=list(native.commands), rules=deepcopy([vars(r) for r in native.rules]),
                        evidence=evidence())

    if cut == 'marker':
        read = v.io._read_file
        def missing(fd: int, name: str, **kw: Any) -> bytes:
            try:
                return read(fd, name, **kw)
            except FileNotFoundError:
                if name == marker.name and not snapshot:
                    displace()
                raise
        monkeypatch.setattr(v.io, '_read_file', missing)
    elif cut == 'pending':
        read_pending = fence.CeremonyFence._read_file
        def retained(self: Any, fd: int, name: str) -> bytes:
            data = read_pending(self, fd, name)
            if name == pending.name and not snapshot:
                displace()
            return data
        monkeypatch.setattr(fence.CeremonyFence, '_read_file', retained)
    else:
        v.head.dial_ip = '192.168.1.40'
        monkeypatch.setattr(headscale_service, 'collect_lan_inventory', lambda: (
            (LANInterface(2, True, False, (v.head.dial_ip,), (24,)),), (LANDefaultRoute(2, v.head.dial_ip),)))
        backend = h.HomeActivationBackend(io=v.io)
        with backend._transactions.locked():
            backend._firewall().enable()
        v.head.dial_ip = '192.168.1.41'
        native.bindings.add(('192.168.1.0/24', v.head.dial_ip))
        verify = refresh.HomeAddressRefresh._verify
        def compensate(self: Any, receipt: Any, *, old: bool) -> None:
            verify(self, receipt, old=old)
            if not old and cut.startswith('undo-'):
                raise OSError('force rollback')
        monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', compensate)
        # Two new adds, two old removes, two old restores, two new removes.
        intents = []
        intent, lock = home_audit.HomeAudit.intent, native.lock
        def after_intent(self: Any, event: Any, **kw: Any) -> Any:
            result = intent(self, event, **kw)
            if event == home_audit.Event.REFRESH:
                intents.append(result)
                if len(intents) == {'add': 1, 'remove': 3, 'undo-add': 5, 'undo-remove': 7}.get(cut):
                    displace()
            return result
        def after_lock(path: str) -> object:
            result = lock(path)
            if cut == 'worker' and intents and not snapshot:
                displace()
            return result
        monkeypatch.setattr(home_audit.HomeAudit, 'intent', after_intent)
        monkeypatch.setattr(native, 'lock', after_lock)

    with pytest.raises(HomeActivationError):
        if cut == 'pending':
            operation = refresh.HomeAddressRefresh(v.io, deadline=time.monotonic() + 180, before_commit=lambda: None)
            with operation._custody() as fd:
                operation.directory = fd
                operation._begin(os.getuid(), v.lifecycle.capture('RefreshHomeAddress', os.getuid()))
                operation._fence(opening=False, receipt=v.initial)
                pending.write_bytes(admission.read_bytes())
                pending.chmod(0o644)
                operation._fence(opening=False, receipt=v.initial)
        else:
            v.refresh_call()
    assert snapshot and snapshot['commands'] == native.commands
    assert snapshot['rules'] == [vars(r) for r in native.rules]
    assert snapshot['evidence'] == evidence()
    for path in (old, directory):
        assert all((path / name).read_bytes() == data for name, data in pair.items())
