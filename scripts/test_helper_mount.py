"""Public helper mounts with test-side native transport seams, no host bus."""
from __future__ import annotations

import importlib.util
import copy
import errno
import fcntl
import json
import os
import sys
import threading
import time
import ssl
import hashlib
import inspect
import io
import subprocess
import stat
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock
from typing import Any

import pytest

from runtime.remote_access import home_activation_backend as backend
from scripts.test_home_activation import store, put_pair, put, encoded, receipt_record, RECEIPT  # noqa: F401
from scripts.test_headscale_custody import fixture as custody, b6_setup, b6_minters  # noqa: F401
from scripts.test_installer_token_custody import fixture as renewal_fixture, renewal_intent, renewal_setup  # noqa: F401
from scripts.test_home_activation_backend import composition, corrupt_composition, ufw_rules, refresh_composition  # noqa: F401
from scripts.test_installer_token_custody import staged_inventory

REAL_THREAD = threading.Thread

# Independent literal expectations: never derived from a production allowlist.
PREPARATION_TOKENS = ('deb-layout-required', 'issuer-state-uncertain', 'account-shape',
    'account-receipt-uncertain', 'foreign-unit', 'foreign-custody', 'publication-uncertain',
    'address-changed', 'account-create-uncertain', 'cleanup-uncertain', 'materializer-uncertain',
    'custody-uncertain', 'inventory', 'no_address', 'multiple_addresses', 'dial_ip', 'dial-ip',
    'occupied-port', 'port-check-uncertain',
    'ready-restart-failed-turn-off', 'activation-retry-later', 'activation-prepared-retry')


def activation_tuple(root: Path) -> tuple[int, int, int]:
    # Direct transport fixtures start on a packaged host with no source pair.
    info = (root / 'var/lib/happyranch-remote-access').stat()
    return info.st_dev, info.st_ino, 0


@pytest.mark.parametrize('category', PREPARATION_TOKENS)
def test_enable_preparation_child_round_trip(
        composition: Any, monkeypatch: pytest.MonkeyPatch, category: str) -> None:
    from runtime.remote_access import helper_generation as generation
    from runtime.remote_access.headscale_service import HeadscaleServiceError
    v = composition
    lifecycle = backend.HelperLifecycleBackend(v.io)
    expected = lifecycle.capture('Enable', os.getuid())
    publication = Mock()
    monkeypatch.setattr(v.io, 'prepare_headscale', Mock(side_effect=HeadscaleServiceError(category)))
    monkeypatch.setattr(v.io, 'publish_home_units', publication)
    monkeypatch.setattr(backend, 'ManagedInstaller', lambda **kw: v.io)
    frames = []
    def child(command: tuple, **kwargs: Any) -> Any:
        if command == ('/usr/sbin/ufw', 'status', 'verbose'):
            return SimpleNamespace(returncode=0, stdout=b'Status: inactive\n')
        assert command == generation.LIFECYCLE_COMMAND
        output, errors = io.StringIO(), io.StringIO()
        with monkeypatch.context() as patch:
            patch.setattr(sys, 'argv', ['home_activation_backend.py'])
            patch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(kwargs['input'])))
            patch.setattr(sys, 'stdout', output)
            patch.setattr(sys, 'stderr', errors)
            code = backend.helper_main()
        frames.append((code, output.getvalue(), errors.getvalue()))
        return SimpleNamespace(returncode=code, stdout=output.getvalue().encode())
    monkeypatch.setattr(generation.subprocess, 'run', child)
    with pytest.raises(Exception) as failure:
        client = generation.HomeLifecycleClient('Enable', os.getuid())
        client.activation = activation_tuple(v.root)
        client.effect('enable', expected, 30)
    assert frames == [(1, json.dumps({'preparationFailure': category}, separators=(',', ':')) + '\n', '')]
    assert type(failure.value).__name__ == 'PreparationFailed'
    assert failure.value.category == category
    assert not publication.called
    # Provisioning preceded preparation: a diagnostic never proves no effect.
    assert v.path('/etc/happyranch/provision.json').exists()


@pytest.mark.parametrize('case', ['message', 'duck', 'cause', 'provision', 'publication',
    'unknown', 'policy_path', 'readiness-timeout', 'partial-cleanup-uncertain',
    'issuer-cleanup-uncertain', 'issuer-partial-cleanup-uncertain', 'bad_type', 'prefix', 'suffix',
    'bad_none', 'bad_int', 'bad_bool', 'bad_dict', 'residue', 'owner', 'provenance',
    'custody', 'quiescence', 'timeout', 'inventory-extra', 'xinventory', 'Inventory', 'inventory\n'])
def test_enable_preparation_provenance_rejected(
        composition: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    from runtime.remote_access.headscale_service import HeadscaleServiceError
    v = composition
    lifecycle = backend.HelperLifecycleBackend(v.io)
    expected = lifecycle.capture('Enable', os.getuid())
    error = HeadscaleServiceError(case)
    if case == 'message':
        error = RuntimeError('inventory SYNTHETIC_PRIVATE_CANARY /synthetic/private-canary 192.0.2.123')
    elif case == 'duck':
        error = RuntimeError('SYNTHETIC_PRIVATE_CANARY')
        error.category = 'inventory'
    elif case == 'cause':
        error = RuntimeError('SYNTHETIC_PRIVATE_CANARY')
        error.__cause__ = HeadscaleServiceError('inventory')
    elif case == 'bad_type':
        error.category = ['inventory']
    elif case in ('bad_none', 'bad_int', 'bad_bool', 'bad_dict'):
        error.category = {'bad_none': None, 'bad_int': 7, 'bad_bool': True, 'bad_dict': {}}[case]
    elif case in ('prefix', 'suffix'):
        error.category = ' inventory' if case == 'prefix' else 'inventory '
    stage = {'provision': 'provision', 'publication': 'publish_home_units'}.get(case, 'prepare_headscale')
    if stage != 'prepare_headscale':
        error = HeadscaleServiceError('inventory')
    monkeypatch.setattr(v.io, stage, Mock(side_effect=error))
    monkeypatch.setattr(backend, 'ManagedInstaller', lambda **kw: v.io)
    request = dict(method='Enable', uid=os.getuid(), step='enable',
                   expected=json.dumps([*activation_tuple(v.root), expected]),
                   deadline=time.monotonic() + 30)
    output, errors = io.StringIO(), io.StringIO()
    with monkeypatch.context() as patch:
        patch.setattr(sys, 'argv', ['home_activation_backend.py'])
        patch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode())))
        patch.setattr(sys, 'stdout', output)
        patch.setattr(sys, 'stderr', errors)
        assert backend.helper_main() == 1
    assert output.getvalue() == '{"preparationFailure":"activation-unverified"}\n'
    assert errors.getvalue() == ''


@pytest.mark.parametrize('method,step', [('Disable', 'cleanup'), ('ReplaceFailed', 'replace')])
def test_thr327_child_failure_step_journal(composition: Any, monkeypatch: pytest.MonkeyPatch,
                                          method: str, step: str) -> None:
    import syslog
    v = composition
    def fail(*args: Any, **kwargs: Any) -> dict:
        raise PermissionError(errno.EACCES, 'synthetic-private-token /private/path https://private.invalid')
    monkeypatch.setattr(backend.HelperLifecycleBackend, 'dispatch', fail)
    monkeypatch.setattr(backend, 'ManagedInstaller', lambda **kw: v.io)
    request = dict(method=method, uid=os.getuid(), step=step, expected=json.dumps([*activation_tuple(v.root), 'synthetic']),
                   deadline=time.monotonic() + 30)
    if step == 'cleanup':
        request['revoke_succeeded'] = False
    output = io.StringIO()
    sent = Mock()
    monkeypatch.setattr(syslog, 'syslog', sent)
    monkeypatch.setattr(sys, 'argv', ['home_activation_backend.py'])
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode())))
    monkeypatch.setattr(sys, 'stdout', output)
    assert backend.helper_main() == 1
    lines, start = inspect.getsourcelines(backend.helper_main)
    line = start + next(i for i, text in enumerate(lines)
        if text.strip() == 'result = HelperLifecycleBackend(io).dispatch(**request, deadline=deadline)')
    source = f' source=runtime/remote_access/home_activation_backend.py:{line}' if method == 'Disable' else ''
    sent.assert_called_once_with(syslog.LOG_WARNING,
        f'remote-access-lifecycle-failure action={"disable" if method == "Disable" else "replace-failed"} '
        f'step={step} item=0 stage=helper_main exception=PermissionError reason="permission-denied"{source}')
    assert all(value not in str(sent.call_args) for value in
        ('synthetic-private-token', '/private/path', 'https://private.invalid'))
    assert output.getvalue() == ''
    assert not v.calls and not v.mints


@pytest.mark.parametrize('raw,code,method,step', [
    (b'{"preparationFailure":"inventory"', 1, 'Enable', 'enable'),
    (b'{"preparationFailure":"inventory"}' + b' ' * 225, 1, 'Enable', 'enable'),
    (b'{"preparationFailure":"inventory","preparationFailure":"inventory"}', 1, 'Enable', 'enable'),
    (b'{"preparationFailure":{"inventory":1}}', 1, 'Enable', 'enable'),
    (b'{"preparationFailure":"inventory","message":"SYNTHETIC_PRIVATE_CANARY"}', 1, 'Enable', 'enable'),
    (b'{"preparationFailure":"inventory"}{}', 1, 'Enable', 'enable'),
    (b'{"preparationFailure":"inventory"}', 0, 'Enable', 'enable'),
    (b'{"preparationFailure":"inventory"}', 2, 'Enable', 'enable'),
    (b'{"preparationFailure":"inventory"}', 1, 'Enable', 'capture'),
    (b'{"preparationFailure":"inventory"}', 1, 'Disable', 'stop'),
])
def test_enable_preparation_private_frame_rejected(
        monkeypatch: pytest.MonkeyPatch, raw: bytes, code: int, method: str, step: str) -> None:
    from runtime.remote_access import helper_generation as generation
    monkeypatch.setattr(generation.subprocess, 'run', lambda *a, **kw: SimpleNamespace(returncode=code, stdout=raw))
    try:
        value = generation.HomeLifecycleClient(method, 1000)._call(step, 'snapshot', 30)
    except Exception as error:
        assert type(error) is generation.GenerationUnavailable
    else:
        # Exit zero remains a success object, never a typed preparation failure.
        assert code == 0 and value == {'preparationFailure': 'inventory'}


@pytest.mark.parametrize('outcome', ['prepared', 'typed', 'completed', 'completed_firewall', 'generic', 'audit', 'settlement', 'uid', 'owner',
    'late', 'auth_deadline', 'disconnect', 'absent_to_new', 'success_audit', 'success_settlement', 'intent', 'flush_error'])
def test_enable_completion_unicast_envelope(
        mount: Any, monkeypatch: pytest.MonkeyPatch, outcome: str) -> None:
    m = mount
    if outcome == 'completed_firewall':
        m.reader.firewall_status.return_value = 'likely_blocked'
    clock = [100.0]
    m.helper.clock = lambda: clock[0]
    m.message.get_member = lambda: 'Enable'
    m.message.get_serial = lambda: 17
    sent, order = [], []
    m.helper.connection.get_unique_name = lambda: ':1.100'
    def signal(destination: str, path: str, interface: str, member: str, body: Any) -> None:
        assert m.helper.inflight is not None
        sent.append((destination, path, interface, member, json.loads(body.unpack()[0])))
        order.append('signal')
        # Flush uses actual bounded worker loop; only native IO is simulated.
    m.helper.connection.emit_signal = signal
    context = SimpleNamespace(push_thread_default=lambda: None, pop_thread_default=lambda: None)
    loop = SimpleNamespace(run=lambda: None, quit=lambda: None)
    m.h.GLib.MainContext = SimpleNamespace(new=lambda: context)
    m.h.GLib.MainLoop = SimpleNamespace(new=lambda *a: loop)
    m.h.GLib.timeout_source_new = lambda *a: SimpleNamespace(set_callback=lambda *a: None,
        attach=lambda *a: None, destroy=lambda: None)
    m.h.Gio.Cancellable = lambda: SimpleNamespace(cancel=lambda: None)
    def flushed(result: Any) -> None:
        order.append('flush')
        if outcome == 'flush_error':
            raise OSError('synthetic flush loss')
    m.helper.connection.flush_finish = flushed
    m.helper.connection.flush = lambda cancel, callback, data: callback(m.helper.connection, None, data)
    original_release = m.helper.release
    def release(capture: Any) -> None:
        order.append('release')
        original_release(capture)
    m.helper.release = release
    def effect(*a: Any, **kw: Any) -> dict:
        if outcome == 'uid':
            m.helper.connection.call_sync.return_value = Variant('', (1001,))
        if outcome == 'owner':
            monkeypatch.setattr(m.h, 'bootstrap_owner', lambda uid: SimpleNamespace(uid=1001))
        if outcome == 'disconnect':
            m.helper.cursors = {}
            m.helper._owner_changed(None, None, None, None, None, Variant('', (':1.42', ':1.42', '')), None)
            assert m.helper.inflight is not None
        if outcome == 'absent_to_new':
            m.reader.current_generation.side_effect = lambda _: 'new-own-generation-and-operation'
        if outcome in ('late', 'auth_deadline'):
            clock[0] = 580 if outcome == 'late' else 350
        if outcome in ('settlement', 'success_settlement'):
            m.helper.lifecycle_operation.complete = Mock(side_effect=RuntimeError('settlement'))
        if outcome in ('typed', 'audit', 'settlement', 'auth_deadline', 'flush_error'):
            raise m.h._helper_generation.PreparationFailed('inventory')
        if outcome == 'generic':
            raise RuntimeError('inventory SYNTHETIC_PRIVATE_CANARY')
        return {'outcome': 'prepared' if outcome == 'prepared' else 'ready', 'residue': []}
    m.reader.effect.side_effect = effect
    if outcome == 'audit':
        m.helper.audit.uncertain = Mock(side_effect=OSError('SYNTHETIC_PRIVATE_CANARY'))
    if outcome == 'success_audit':
        m.helper.audit.outcome = Mock(side_effect=OSError('synthetic audit loss'))
    if outcome == 'intent':
        m.helper.audit.intent = Mock(side_effect=OSError('synthetic intent loss'))
    m.admit()
    m.helper._reply.assert_called_once_with(m.message, 'accepted')
    assert not m.helper._error.called
    assert m.reader.effect.call_count == (0 if outcome == 'intent' else 1)
    if outcome in ('uid', 'owner', 'late', 'disconnect'):
        assert sent == []
    else:
        expected = dict(method='Enable', correlation=dict(serial=17, owner=':1.100'),
                        outcome='completed' if outcome in ('completed', 'completed_firewall', 'absent_to_new') else 'failed')
        if outcome in ('typed', 'audit', 'settlement', 'auth_deadline', 'flush_error'):
            expected['category'] = 'inventory'
        if outcome in ('generic', 'success_audit', 'success_settlement', 'intent'):
            expected['category'] = 'activation-unverified'
        if outcome == 'prepared':
            expected['category'] = 'activation-prepared-retry'
        if outcome == 'completed_firewall':
            expected['firewallWarning'] = 'likely_blocked'
        assert sent == [(':1.42', m.h.OBJECT_PATH, m.h.INTERFACE, 'LifecycleCompleted', expected)]
        assert order.index('signal') < order.index('flush') < order.index('release')
    assert m.helper.inflight is None
    assert m.helper.lifecycle_result['outcome'] == ('ready' if outcome in ('completed', 'completed_firewall', 'uid', 'owner', 'disconnect', 'absent_to_new') else 'in_progress' if outcome == 'prepared' else 'uncertain')
    if outcome == 'audit':
        assert json.loads(m.helper.audit.path.read_text().splitlines()[-1])['stage'] == 'intent'


@pytest.mark.parametrize('case', ['timeout', 'empty', 'unexpected', 'late'])
def test_enable_child_failure_remains_unknown(monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    from runtime.remote_access import helper_generation as generation
    clock = [100.0]
    monkeypatch.setattr(generation.time, 'monotonic', lambda: clock[0])
    def child(*a: Any, **kw: Any) -> Any:
        if case == 'timeout':
            raise subprocess.TimeoutExpired('synthetic', 30)
        if case == 'late':
            clock[0] = 130
        return SimpleNamespace(returncode=2 if case == 'unexpected' else 1,
            stdout=b'{"preparationFailure":"inventory"}' if case == 'late' else b'')
    monkeypatch.setattr(generation.subprocess, 'run', child)
    with pytest.raises(generation.GenerationUnavailable) as failure:
        client = generation.HomeLifecycleClient('Enable', 1000)
        client.activation = (1, 2, 0)
        client.effect('enable', 'snapshot', 30)
    assert failure.value.category == ('timeout' if case in ('timeout', 'late') else 'unknown')


def test_enable_worker_start_failure_has_no_second_reply(mount: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    m = mount
    m.message.get_member = lambda: 'Enable'
    monkeypatch.setattr(m.h.threading, 'Thread', lambda *a, **kw:
        SimpleNamespace(start=Mock(side_effect=RuntimeError('SYNTHETIC_PRIVATE_CANARY'))))
    m.admit()
    m.helper._reply.assert_called_once_with(m.message, 'accepted')
    assert not m.helper._error.called and not m.reader.effect.called
    assert m.helper.inflight is None and m.helper.exit_requested


def test_enable_preparation_production_trace(
        composition: Any, mount: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from runtime.remote_access import helper_generation as generation
    v, m = composition, mount
    m.message.get_member = lambda: 'Enable'
    m.message.get_serial = lambda: 17
    m.helper.connection.get_unique_name = lambda: ':1.100'
    m.helper.connection.call_sync.return_value = Variant('', (os.getuid(),))
    monkeypatch.setattr(m.h, 'bootstrap_owner', lambda uid: SimpleNamespace(uid=uid))
    # Same exception identity across the test-side isolated module loader.
    monkeypatch.setattr(m.h._helper_generation, 'PreparationFailed', generation.PreparationFailed)
    lifecycle = backend.HelperLifecycleBackend(v.io)
    m.reader.current_generation.side_effect = lambda _: lifecycle.capture('Enable', os.getuid())
    monkeypatch.setattr(backend, 'ManagedInstaller', lambda **kw: v.io)
    children, signals = [], []
    def child(command: tuple, **kwargs: Any) -> Any:
        if command == ('/usr/sbin/ufw', 'status', 'verbose'):
            return SimpleNamespace(returncode=0, stdout=b'Status: inactive\n')
        assert command == generation.LIFECYCLE_COMMAND
        out, err = io.StringIO(), io.StringIO()
        with monkeypatch.context() as patch:
            patch.setattr(sys, 'argv', ['home_activation_backend.py'])
            patch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(kwargs['input'])))
            patch.setattr(sys, 'stdout', out)
            patch.setattr(sys, 'stderr', err)
            code = backend.helper_main()
        children.append(dict(exit=code, stdout=out.getvalue(), stderr=err.getvalue()))
        return SimpleNamespace(returncode=code, stdout=out.getvalue().encode())
    monkeypatch.setattr(generation.subprocess, 'run', child)
    def effect(step: str, expected: str, remaining: float, **kw: Any) -> dict:
        # Existing bad kernel input, not a changed collector or fake exception.
        v.head.kernel_case = 'truncated'
        client = generation.HomeLifecycleClient('Enable', os.getuid())
        client.activation = activation_tuple(v.root)
        return client.effect(step, expected, remaining)
    m.reader.effect.side_effect = effect
    def signal(destination: str, path: str, interface: str, member: str, body: Any) -> None:
        assert m.helper.inflight is not None
        signals.append(dict(destination=destination, sender=':1.100', path=path, interface=interface,
                            member=member, signature='s', raw=body.unpack()[0]))
    m.helper.connection.emit_signal = signal
    context = SimpleNamespace(push_thread_default=lambda: None, pop_thread_default=lambda: None)
    loop = SimpleNamespace(run=lambda: None, quit=lambda: None)
    m.h.GLib.MainContext = SimpleNamespace(new=lambda: context)
    m.h.GLib.MainLoop = SimpleNamespace(new=lambda *a: loop)
    m.h.GLib.timeout_source_new = lambda *a: SimpleNamespace(set_callback=lambda *a: None,
        attach=lambda *a: None, destroy=lambda: None)
    m.h.Gio.Cancellable = lambda: SimpleNamespace(cancel=lambda: None)
    m.helper.connection.flush_finish = lambda result: None
    m.helper.connection.flush = lambda cancel, callback, data: callback(m.helper.connection, None, data)
    m.admit()
    m.helper._reply.assert_called_once_with(m.message, 'accepted')
    assert m.reader.effect.call_count == 1 and len(children) == len(signals) == 1
    assert children == [dict(exit=1, stdout='{"preparationFailure":"inventory"}\n', stderr='')]
    assert json.loads(signals[0]['raw']) == dict(method='Enable', outcome='failed', category='inventory',
                                                correlation=dict(serial=17, owner=':1.100'))
    assert v.path('/etc/happyranch/provision.json').exists()
    assert m.helper.lifecycle_result == dict(outcome='uncertain', residue=[])
    target = os.environ.get('ENABLE_PREPARATION_TRACE')
    if target:
        sources = [backend.__file__, generation.__file__, m.h.__file__]
        Path(target).write_text(json.dumps(dict(child=children[0], signal=signals[0],
            sourceDigests={Path(p).name: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in sources}),
            sort_keys=True) + '\n')


@pytest.mark.parametrize('method', ['Status', 'StatusV2'])
@pytest.mark.parametrize('leftover', ['empty', 'expired', 'health.json', '.health-7', 'unknown', 'mode',
    'symlink', 'hardlink', 'oversize', 'bound', 'state', 'observer', 'verifier', 'active'])
def test_thr327_replacement_runtime_status(
        renewal_fixture: Any, mount: Any, monkeypatch: pytest.MonkeyPatch,
        method: str, leftover: str) -> None:
    """The actual v2 replacement's closed output must be usable by Enable/Status."""
    from scripts.test_installer_token_custody import prepared_replacement, module
    f, m = renewal_fixture, mount
    # Match installed package custody, as in the existing renewal_setup fixture;
    # the source checkout itself may be group-writable.
    source = f.inputs / 'route_policy.json'
    source.write_bytes(Path(module.__file__).with_name('route_policy.json').read_bytes())
    source.chmod(0o644)
    monkeypatch.setattr(module, '__file__', str(f.inputs / 'installer.py'))
    f.installer.layout = 'deb'
    f.installer.units = module.managed_units('deb')
    lookup_user, lookup_group = f.installer._lookup_user, f.installer._lookup_group
    def absent_headscale(name: str, lookup: Any) -> Any:
        if name == 'happyranch-headscale':
            raise KeyError(name)
        return lookup(name)
    f.installer._lookup_user = lambda name: absent_headscale(name, lookup_user)
    f.installer._lookup_group = lambda name: absent_headscale(name, lookup_group)
    payload = f.root / 'opt/happyranch-desktop'
    for name in ('bin/happyranch-tsnet-sidecar', 'python/bin/python3.12'):
        path = payload / name
        path.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
        path.write_bytes(b'synthetic packaged executable')
        path.chmod(0o755)
        for ancestor in path.parents:
            if ancestor == f.root:
                break
            ancestor.chmod(0o755)
    (payload / 'python/bin/python3').symlink_to('python3.12')
    manager, parent, _ = prepared_replacement(f)
    (parent / 'install-transaction.json').unlink()
    (parent / 'provision.json').unlink()  # Real unrecorded manual install.
    release = (parent / 'release-daemon.json').read_bytes()
    runtime = f.root / 'run/happyranch-tsnet-sidecar'
    candidate = f.installer.replacement_inventory()
    with pytest.raises(module.InstallerError, match='replacement paused after stop intent'):
        f.installer.begin_replacement(expected_release_uid=os.getuid(),
            expected_generation=candidate.inventory_generation)
    journal = parent / 'install-transaction.json'
    for _ in range(8):
        if not journal.exists():
            break
        try:
            f.installer.replace_failed()
        except module.InstallerError as error:
            assert 'replacement paused after' in str(error)
    assert not journal.exists()
    assert (parent / 'release-daemon.json').read_bytes() == release
    assert json.loads((parent / 'provision.json').read_bytes())['version'] == 1
    if leftover not in ('empty', 'expired'):
        name = '.health-7' if leftover == '.health-7' else 'unknown' if leftover == 'unknown' else 'health.json'
        target = runtime / name
        target.write_bytes(b'{"ready":true,"stale":true}')
        target.chmod(0o600 if name == '.health-7' else 0o644)
        if leftover == 'mode': target.chmod(0o666)
        if leftover == 'symlink':
            target.unlink()
            target.symlink_to(parent / 'policy.json')
        if leftover == 'hardlink': os.link(target, runtime / '.health-8')
        if leftover == 'oversize': target.write_bytes(b'x' * (module._RUNTIME_DIAGNOSTIC_BYTES + 1))
        if leftover == 'bound':
            for index in range(module._RUNTIME_DIAGNOSTIC_LIMIT):
                path = runtime / f'.health-{index}'
                path.write_bytes(b'')
                path.chmod(0o600)
        if leftover == 'state':
            path = f.root / 'var/lib/happyranch-tsnet-sidecar/tailscaled.state'
            path.write_bytes(b'synthetic private state')
            path.chmod(0o600)
        if leftover in ('observer', 'verifier'):
            import socket
            path = runtime / 'observe.sock' if leftover == 'observer' else f.root / 'run/happyranch-release-verifier/control.sock'
            path.parent.mkdir(mode=0o755, exist_ok=True)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.bind(f'/proc/self/fd/{directory}/{path.name}')
            finally:
                os.close(directory)
            path.chmod(0o600 if leftover == 'observer' else 0o660)
        if leftover == 'active': manager.states[module.UNITS[1]] = 'active'
    if leftover in ('empty', 'expired', 'health.json', '.health-7'):
        assert f.installer.inventory().detail == 'staged-inert'
    if leftover == 'expired':
        from scripts.test_installer_token_custody import expire_staged_policy
        expire_staged_policy(f, monkeypatch)
    state = f.root / 'var/lib/happyranch-remote-access'
    state.mkdir(mode=0o700)
    run = f.installer._run
    f.installer._run = lambda args, **kw: (0, '') if args == ['ps', '-eo', 'ruid=,euid=,suid=,fuid='] else run(args, **kw)
    show = manager.show_properties
    manager.show_properties = lambda name, properties: {key: value for key, value in {
        **show(name, tuple(key for key in properties if key != 'Names')), 'Names': name,
    }.items() if key in properties}
    lifecycle = backend.HelperLifecycleBackend(f.installer)
    failures = []
    def capture(_: float) -> str:
        try:
            return lifecycle.capture('Enable', os.getuid())
        except Exception as error:
            import traceback
            failures.append((str(error), [frame.name for frame in traceback.extract_tb(error.__traceback__)]))
            raise
    m.reader.current_generation.side_effect = capture
    m.reader.setup_status.side_effect = lambda _: lifecycle.setup_status(os.getuid())
    m.helper.connection.call_sync.return_value = Variant('', (os.getuid(),))
    monkeypatch.setattr(m.h, 'bootstrap_owner', lambda uid: SimpleNamespace(uid=uid))
    m.helper.control = m.h.ControlClient(str(f.root / 'absent-connector.sock'))
    m.helper.cursors = {}
    m.helper.generations = SimpleNamespace(current_generation=lambda _: None)
    m.message.get_member = lambda: method
    monkeypatch.setattr(m.h.threading, 'Thread', lambda target, args=(), **kw:
                        SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(m.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
    m.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
    m.message.new_method_reply = lambda: reply
    m.message.new_method_error_literal = Mock(side_effect=lambda name, code: SimpleNamespace(name=name, code=code))
    m.helper.connection.send_message = Mock()
    m.helper._reply = m.h.RemoteAccessHelper._reply.__get__(m.helper)
    m.helper._error = m.h.RemoteAccessHelper._error.__get__(m.helper)
    before = staged_inventory(f)
    manager.calls.clear()
    m.helper._dispatch(m.message)
    if leftover not in ('empty', 'expired', 'health.json', '.health-7'):
        assert m.message.new_method_error_literal.called
        assert 'host_state_unrecognized' in m.message.new_method_error_literal.call_args.args[0]
        assert staged_inventory(f) == before
        assert all(call[0] == 'show' for call in manager.calls)
        return
    assert not m.message.new_method_error_literal.called, (m.message.new_method_error_literal.call_args, failures)
    result = json.loads(reply.body.unpack()[0])
    assert (result['phase'] if method == 'Status' else result['setup']['state']) == 'off'
    assert json.loads(lifecycle.capture('Enable', os.getuid()))['prestate'] == 'staged-inert'
    assert staged_inventory(f) == before
    assert all(call[0] == 'show' for call in manager.calls)
    assert not m.helper.authority.call.called and not m.reader.effect.called


@pytest.mark.parametrize('case', ['residue', 'policy-drift', 'non-shipped', 'shipped-custody'])
def test_thr327_capture_refusal_transport(composition: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    from runtime.remote_access import helper_generation as generation
    v = composition
    v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    if case == 'residue':
        runtime = v.path('/run/happyranch-tsnet-sidecar')
        runtime.mkdir(mode=0o755)
        (runtime / 'unknown').write_bytes(b'synthetic-private-canary')
    elif case == 'shipped-custody':
        (v.root / 'package/route_policy.json').chmod(0o666)
    else:
        policy_path = v.path('/etc/happyranch/policy.json')
        if case == 'policy-drift':
            policy_path.write_bytes(policy_path.read_bytes() + b' ')
        else:
            policy = json.loads(policy_path.read_bytes())
            policy['artifact']['allow'] = policy['artifact']['allow'][:-1]
            policy_path.write_bytes(json.dumps(policy, sort_keys=True).encode())
            provision_path = v.path('/etc/happyranch/provision.json')
            provision = json.loads(provision_path.read_bytes())
            provision['digests']['policy.json'] = hashlib.sha256(policy_path.read_bytes()).hexdigest()
            provision_path.write_bytes(json.dumps(provision, sort_keys=True).encode())
    before, calls = staged_inventory(v.fixture), list(v.calls)
    writes = []
    monkeypatch.setattr(v.io, '_renew_policy_locked', lambda **kwargs: writes.append('renew'))
    monkeypatch.setattr(backend, 'ManagedInstaller', lambda **kw: v.io)
    frames = []
    def child(command: tuple, **kwargs: Any) -> Any:
        output = io.StringIO()
        with monkeypatch.context() as patch:
            patch.setattr(sys, 'argv', ['home_activation_backend.py'])
            patch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(kwargs['input'])))
            patch.setattr(sys, 'stdout', output)
            code = backend.helper_main()
        frames.append(output.getvalue())
        return SimpleNamespace(returncode=code, stdout=frames[-1].encode())
    monkeypatch.setattr(generation.subprocess, 'run', child)
    with pytest.raises(generation.GenerationUnavailable) as failure:
        generation.HomeLifecycleClient('Enable', os.getuid()).current_generation(2)
    category = {'residue': 'residue', 'shipped-custody': 'custody'}.get(case, 'provenance')
    assert getattr(failure.value, 'category', None) == category
    assert json.loads(frames[0]) == {'refusal': category}
    assert staged_inventory(v.fixture) == before and v.calls == calls and writes == []
    assert 'canary' not in ''.join(frames) and str(v.root) not in ''.join(frames)
    for frame in ({'refusal': 'private/path'}, {'refusal': {}}, {'refusal': 'owner', 'private': 'canary'}, {}):
        monkeypatch.setattr(generation.subprocess, 'run', lambda *args, **kw:
            SimpleNamespace(returncode=1, stdout=json.dumps(frame).encode()))
        with pytest.raises(generation.GenerationUnavailable) as failure:
            generation.HomeLifecycleClient('Enable', os.getuid()).current_generation(2)
        assert failure.value.category == 'unknown'


@pytest.mark.parametrize('method', ['Enable', 'Disable', 'ReplaceFailed', 'IssueInvite', 'CancelInvite', 'RecoverInvite'])
@pytest.mark.parametrize('category', ['custody', 'unverified', 'not_applicable'])
def test_thr327_lifecycle_capture_refusal_dbus(mount: Any, method: str, category: str) -> None:
    m = mount
    m.message.get_member = lambda: method
    m.reader.current_generation.side_effect = m.h._helper_generation.GenerationUnavailable(category)
    m.helper._dispatch(m.message)
    m.helper._error.assert_called_once_with(m.message, 'host-state-unrecognized-' + category)
    assert not m.reader.effect.called and not m.helper.authority.call.called
    assert m.helper.inflight is None


@pytest.mark.parametrize('method,prestate,category', [
    ('Disable', 'clean', 'not_applicable'), ('Disable', 'prepared', 'not_applicable'),
    ('ReplaceFailed', 'clean', 'not_applicable'), ('ReplaceFailed', 'prepared', 'not_applicable'),
    ('ReplaceFailed', 'ready', 'not_applicable'), ('ReplaceFailed', 'failed', 'not_applicable'),
    ('Enable', 'partial', 'custody'),
    *((method, prestate, 'not_applicable') for method in ('IssueInvite', 'CancelInvite', 'RecoverInvite')
      for prestate in ('clean', 'prepared')),
    *((method, 'off-unsafe', 'custody') for method in ('IssueInvite', 'CancelInvite', 'RecoverInvite')),
])
def test_thr327_lifecycle_capture_named_child(composition: Any, monkeypatch: pytest.MonkeyPatch,
                                             method: str, prestate: str, category: str) -> None:
    from dataclasses import replace
    from runtime.remote_access import helper_generation as generation
    v, uid = composition, os.getuid()
    if prestate == 'off-unsafe':
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
        v.path('/etc/happyranch/sidecar.json').chmod(0o666)
    elif prestate == 'prepared':
        with v.transactions.locked() as directory:
            v.lifecycle._enable_staging(uid, 'clean', directory, time.monotonic() + 480)
    elif prestate != 'clean':
        v.lifecycle.dispatch('Enable', uid, 'enable', v.lifecycle.capture('Enable', uid),
                             deadline=time.monotonic() + 480)
        v.observers.close()
        if prestate == 'partial':
            v.path('/etc/happyranch/headscale').chmod(0o777)
        if prestate == 'failed':
            v.path('/var/lib/happyranch-remote-access/home-activation.json').write_bytes(
                replace(v.receipts.current(), phase='failed_uncertain').to_bytes())
    before, calls, mints = staged_inventory(v.fixture), list(v.calls), list(v.mints)
    monkeypatch.setattr(backend, 'ManagedInstaller', lambda **kw: v.io)
    frames = []
    def child(command: tuple, **kwargs: Any) -> Any:
        output = io.StringIO()
        with monkeypatch.context() as patch:
            patch.setattr(sys, 'argv', ['home_activation_backend.py'])
            patch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(kwargs['input'])))
            patch.setattr(sys, 'stdout', output)
            code = backend.helper_main()
        frames.append(output.getvalue())
        return SimpleNamespace(returncode=code, stdout=frames[-1].encode())
    monkeypatch.setattr(generation.subprocess, 'run', child)
    with pytest.raises(generation.GenerationUnavailable) as failure:
        generation.HomeLifecycleClient(method, uid).current_generation(30)
    assert failure.value.category == category
    assert json.loads(frames[0]) == {'refusal': category}
    assert staged_inventory(v.fixture) == before and v.calls == calls and v.mints == mints


@pytest.mark.parametrize('category', ['residue', 'owner', 'provenance', 'custody', 'inventory',
    'quiescence', 'timeout', 'unknown', 'unverified'])
def test_thr327_status_category_dbus(mount: Any, monkeypatch: pytest.MonkeyPatch, category: str) -> None:
    m = mount
    m.helper.control.status = Mock(side_effect=m.h.Refused('unavailable'))
    m.reader.current_generation.side_effect = m.h._helper_generation.GenerationUnavailable(category)
    m.reader.setup_status.side_effect = m.h._helper_generation.GenerationUnavailable(category)
    m.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    m.message.new_method_error_literal = Mock(return_value=object())
    m.helper.connection.send_message = Mock()
    with pytest.raises(m.h.Refused) as failure:
        m.helper._status_snapshot(1000, time.monotonic() + 2)
    m.h.RemoteAccessHelper._error(m.helper, m.message, failure.value.category)
    category = 'unverified' if category == 'unknown' else category
    m.message.new_method_error_literal.assert_called_once_with(
        m.h.INTERFACE + '.Error.host_state_unrecognized_' + category, 'host-state-unrecognized-' + category)
    assert not m.reader.effect.called and not m.helper.authority.call.called


def test_clean_enable_empty_environment_account_tools(
        composition: Any, mount: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from runtime.remote_access import service_manager

    v, m = composition, mount
    native = v.io._run
    entered, proceed = threading.Event(), threading.Event()
    probes, child_exits, workers = [], [], []
    m.message.get_member = lambda: 'Enable'
    m.helper.connection.call_sync.return_value = Variant('', (os.getuid(),))
    monkeypatch.setattr(m.h, 'bootstrap_owner', lambda uid: SimpleNamespace(uid=uid))
    m.reader.current_generation.side_effect = lambda _: v.lifecycle.capture('Enable', os.getuid())

    def run(argv: list[str], **kwargs: Any) -> tuple[int, str]:
        name = Path(argv[0]).name
        if name in ('useradd', 'userdel', 'groupdel'):
            entered.set()
            assert proceed.wait(2), 'local account-tool probe was not released'
            try:
                # Exercise the shipped executable selection without modifying
                # host accounts; only the existing synthetic NSS is mutated.
                result = subprocess.run([argv[0], '--help'], env={}, cwd='/',
                    capture_output=True, timeout=2, check=False)
                code = result.returncode
            except FileNotFoundError:
                code = 127
            probes.append((argv[0], code))
            if code or argv[1:] == ['--help']:
                return code, ''
        return native([name, *argv[1:]] if name in ('useradd', 'userdel', 'groupdel') else argv, **kwargs)

    def installer(*, layout: str, manager: Any, run: Any) -> Any:
        assert layout == 'deb'
        v.io._run, v.io.manager = run, manager
        return v.io

    monkeypatch.setattr(service_manager, '_default_run', run)
    monkeypatch.setattr(backend, 'ManagedInstaller', installer)

    def effect(step: str, expected: str, remaining: float, **kwargs: Any) -> dict:
        request = dict(method='Enable', uid=os.getuid(), step=step,
            expected=json.dumps([*activation_tuple(v.root), expected]), deadline=time.monotonic() + remaining)
        output = io.StringIO()
        with monkeypatch.context() as patch:
            patch.setattr(sys, 'argv', ['home_activation_backend.py'])
            patch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode())))
            patch.setattr(sys, 'stdout', output)
            code = backend.helper_main()
        child_exits.append(code)
        if code:
            raise m.h._helper_generation.GenerationUnavailable()
        return json.loads(output.getvalue())

    m.reader.effect.side_effect = effect

    def worker(*, target: Any, args: tuple, **kwargs: Any) -> Any:
        thread = REAL_THREAD(target=target, args=args, **kwargs)
        workers.append(thread)
        return thread

    monkeypatch.setattr(m.h.threading, 'Thread', worker)
    # The composition's observation servers already use their captured real
    # thread factory; only the public helper's lifecycle worker is collected.
    m.admit()
    try:
        assert entered.wait(2), 'accepted worker never reached account preparation'
        capture = m.helper.lifecycle_operation.capture
        assert m.helper.inflight is capture and child_exits == []
        loop = SimpleNamespace(quit=Mock())
        m.helper.last_activity = -100  # Idle time alone cannot retire an effect.
        assert m.helper._idle(loop) is True
        loop.quit.assert_not_called()
        assert m.helper.inflight is capture and m.helper.name_owned
    finally:
        proceed.set()
        for thread in workers:
            thread.join(timeout=4)
    assert all(not thread.is_alive() for thread in workers)
    rows = [json.loads(line) for line in m.helper.audit.path.read_text().splitlines()]
    print(json.dumps(dict(probes=probes, child_exits=child_exits,
        outcome=m.helper.lifecycle_result, receipt_present=v.receipts.current() is not None,
        audit_stages=[row['stage'] for row in rows], slot_released=m.helper.inflight is None), sort_keys=True))
    assert m.helper.lifecycle_result == {'outcome': 'ready', 'residue': []}, 'clean Enable child did not publish READY'
    assert child_exits == [0] and len(probes) == 2 and all(code == 0 for _, code in probes)
    assert v.receipts.current().phase == 'ready'
    assert [row['stage'] for row in rows] == ['intent', 'outcome']
    assert m.helper.inflight is None
    for tool in ('userdel', 'groupdel'):
        assert v.io._run([tool, '--help'], timeout=2) == (0, ''), tool
    print(json.dumps(dict(cleanup_tool_probes=probes[2:]), sort_keys=True))


class Variant:
    def __init__(self, signature: str, value: Any) -> None:
        self.value = value

    def unpack(self) -> Any:
        return self.value


PUBLIC_LIFECYCLE = {
    'Enable': 'enable', 'ReplaceFailed': 'replace-failed', 'Disable': 'disable',
    'RefreshHomeAddress': 'refresh-home-address',
    'RetryPolicyRenewal': 'retry-policy-renewal', 'IssueInvite': 'issue-invite',
    'CancelInvite': 'cancel-invite', 'RecoverInvite': 'recover-invite',
}


def test_enable_admission_diagnostic_preserves_refusal(
        mount: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    import syslog

    sent = Mock()
    monkeypatch.setattr(syslog, 'syslog', sent)
    mount.message.get_member = lambda: 'Enable'
    mount.reader.current_generation.side_effect = RuntimeError('synthetic-secret /private/path :12345')
    mount.helper._dispatch(mount.message)
    mount.helper._error.assert_called_once_with(mount.message, 'unavailable')
    assert not mount.helper.authority.call.called and not mount.reader.effect.called
    sent.assert_called_once_with(syslog.LOG_WARNING,
        'remote-access-enable-refusal origin=helper stage=dispatch.admission.capture exception=RuntimeError')
    assert capsys.readouterr() == ('', '')


@pytest.mark.parametrize('journal_fails', [False, True])
def test_enable_child_diagnostic_preserves_closed_exit(
        monkeypatch: pytest.MonkeyPatch, capsys: Any, tmp_path: Path, journal_fails: bool) -> None:
    import syslog

    sent = Mock(side_effect=OSError('synthetic-journal-secret') if journal_fails else None)
    monkeypatch.setattr(syslog, 'syslog', sent)
    monkeypatch.setattr(sys, 'argv', ['home_activation_backend.py'])
    request = dict(method='Enable', uid=1000, step='capture', expected=None,
                   deadline=time.monotonic() + 30)
    state = tmp_path / 'var/lib/happyranch-remote-access'
    state.mkdir(mode=0o700, parents=True)
    for parent in (tmp_path / 'var', tmp_path / 'var/lib'):
        parent.chmod(0o755)
    native = backend.ManagedInstaller(root=tmp_path, root_owner=(os.getuid(), os.getgid()))
    monkeypatch.setattr(backend, 'ManagedInstaller', lambda **_: native)
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode())))
    monkeypatch.setattr(os, 'geteuid', lambda: 0)
    monkeypatch.setattr(backend.HomeActivationStore, 'current',
                        Mock(side_effect=OSError('synthetic-secret /private/path :12345')))
    assert backend.helper_main() == 1
    sent.assert_called_once_with(syslog.LOG_WARNING,
        'remote-access-enable-refusal origin=child stage=child.dispatch.capture exception=OSError')
    assert capsys.readouterr() == ('{"refusal": "unverified"}\n', '')


@pytest.mark.parametrize('method', ['ApprovePending', 'RejectPending', 'RevokeSelected'])
@pytest.mark.parametrize('unsafe', [False, True])
def test_thr327_off_device_actions_refuse(composition: Any, mount: Any,
                                          monkeypatch: pytest.MonkeyPatch, method: str, unsafe: bool) -> None:
    v, m, uid = composition, mount, os.getuid()
    if unsafe:
        corrupt_composition(v, 'partial')
    m.helper.connection.call_sync.return_value = Variant('', (uid,))
    m.helper.control = m.h.ControlClient(str(v.root / 'absent-connector.sock'))
    m.reader.current_generation.side_effect = lambda _: v.lifecycle.capture('Enable', uid)
    m.message.get_member = lambda: method
    before, calls, mints = staged_inventory(v.fixture), list(v.calls), list(v.mints)
    m.helper._dispatch(m.message)
    m.helper._error.assert_called_once_with(m.message, 'host-state-unrecognized-' +
                                           ('unverified' if unsafe else 'not_applicable'))
    assert staged_inventory(v.fixture) == before and v.calls == calls and v.mints == mints
    assert not m.helper.authority.call.called and not m.reader.effect.called
    assert m.helper.inflight is None and not m.helper.audit.path.exists()


@pytest.mark.parametrize('case', ['clean', 'partial', 'failed', 'pending', 'uid', 'unsafe', 'unknown', 'txn', 'source', 'audit', 'headscale-mode', 'clean-ca', 'clean-unit'])
def test_public_enable_composes_or_refuses_before_auth(
    composition: Any, mount: Any, monkeypatch: pytest.MonkeyPatch, case: str,
) -> None:
    v, m = composition, mount
    if case != 'clean': corrupt_composition(v, case)
    uid = os.getuid() + (case == 'uid')
    m.message.get_member = lambda: 'Enable'
    m.helper.connection.call_sync.return_value = Variant('', (uid,))
    monkeypatch.setattr(m.h, 'bootstrap_owner', lambda uid: SimpleNamespace(uid=uid))
    m.reader.current_generation.side_effect = lambda _: v.lifecycle.capture('Enable', uid)
    def effect(step: str, expected: str, remaining: float, **kw: Any) -> dict:
        assert json.loads(m.helper.audit.path.read_text().splitlines()[-1])['stage'] == 'intent'
        return v.lifecycle.dispatch('Enable', uid, step, expected, deadline=time.monotonic() + remaining)
    m.reader.effect.side_effect = effect
    before, calls = staged_inventory(v.fixture), list(v.calls)
    if case == 'clean': m.admit()
    else: m.helper._dispatch(m.message)
    if case == 'clean':
        assert m.helper.lifecycle_result == {'outcome': 'ready', 'residue': []}
        assert m.helper.authority.call.call_args.args[1].unpack()[1] == 'ai.happyranch.remote-access.enable'
        rows = [json.loads(line) for line in m.helper.audit.path.read_text().splitlines()]
        assert [row['stage'] for row in rows] == ['intent', 'outcome']
        assert m.helper.inflight is None and len(v.mints) == 1
    else:
        assert not m.helper.authority.call.called and not m.reader.effect.called
        assert not m.helper.audit.path.exists() and not m.helper._reply.called
        assert staged_inventory(v.fixture) == before and v.calls == calls and not v.mints


@pytest.mark.parametrize('method,action', PUBLIC_LIFECYCLE.items())
def test_public_lifecycle_introspection_and_fresh_auth(mount: Any, method: str, action: str) -> None:
    v = mount
    methods = {node.attrib['name']: node for node in ET.fromstring(v.h.INTROSPECTION).findall('.//method')}
    assert method in v.h.METHODS and method in methods
    assert [arg.attrib for arg in methods[method]] == [{'name': 'result', 'type': 's', 'direction': 'out'}]
    policy = ET.parse(Path(__file__).resolve().parents[1] /
                      'packaging/linux/polkit/ai.happyranch.remote-access.policy')
    defaults = policy.find('.//action[@id="ai.happyranch.remote-access.' + action + '"]/defaults')
    assert {node.tag: node.text for node in defaults} == {
        'allow_any': 'no', 'allow_inactive': 'no', 'allow_active': 'auth_admin'}
    v.message.get_member = lambda: method
    ids = []
    for _ in range(2):
        v.helper._dispatch(v.message)
        capture = v.helper.inflight
        assert capture is not None and capture.method == method and capture.uid == 1000
        assert capture.deadline == 220  # Auth never exceeds its original 120 seconds.
        call = v.helper.authority.call.call_args
        assert call.args[0] == 'CheckAuthorization'
        subject, actual, details, flags, cancellation = call.args[1].unpack()
        assert subject[0] == 'system-bus-name' and subject[1]['name'].unpack() == ':1.42'
        assert actual == 'ai.happyranch.remote-access.' + action and flags == 1
        assert details and cancellation
        ids.append(cancellation)
        v.helper._authorized(v.helper.authority, Variant('', ((False, False, {}),)), capture)
        assert v.helper.inflight is None
        v.renew()
    assert ids[0] != ids[1] and v.helper.authority.call.call_count == 2
    assert not v.effects and not v.reader.effect.called and not v.helper.audit.path.exists()
    assert not v.helper._reply.called and v.helper._error.call_count == 2


@pytest.mark.parametrize('method', PUBLIC_LIFECYCLE)
@pytest.mark.parametrize('case,category', [
    ('input', 'invalid-request'), ('fd', 'invalid-request'), ('interface', 'unknown-method'),
    ('unknown', 'unknown-method'), ('sender', 'invalid-request'),
    ('uid', 'wrong-uid'), ('owner', 'owner_mismatch'), ('busy', 'busy'), ('arrival', 'busy'),
    ('denied', 'denied'), ('cancelled', 'denied'), ('timeout', 'expired'),
])
def test_public_lifecycle_refusal_has_no_effect_or_audit(
        mount: Any, monkeypatch: pytest.MonkeyPatch, method: str, case: str, category: str) -> None:
    v = mount
    v.message.get_member = lambda: method
    sentinel = object() if case == 'busy' else None
    v.helper.inflight = sentinel
    if case == 'input': v.message.get_signature = lambda: 's'
    if case == 'fd': v.message.get_unix_fd_list = lambda: SimpleNamespace(get_length=lambda: 1)
    if case == 'interface': v.message.get_interface = lambda: 'untrusted.Interface'
    if case == 'unknown': v.message.get_member = lambda: 'RefreshHomeAddressWithAddress'
    if case == 'sender': v.message.get_sender = lambda: 'caller.selected'
    if case == 'uid':
        # Native credential lookup succeeds, but the B8 release-owner pin differs.
        v.helper.connection.call_sync.return_value = Variant('', (1001,))
        monkeypatch.setattr(v.h, 'bootstrap_owner', lambda uid: SimpleNamespace(uid=uid))
        v.helper.release_uid = 1000
    if case == 'owner':
        def refuse_owner(uid: int) -> None:
            raise v.h.OwnerRefused('owner_mismatch')
        monkeypatch.setattr(v.h, 'bootstrap_owner', refuse_owner)
    v.helper._dispatch(v.message, busy_on_arrival=case == 'arrival')
    if case in ('denied', 'cancelled', 'timeout'):
        capture = v.helper.inflight
        assert capture is not None and v.helper.authority.call.call_count == 1
        if case == 'timeout':
            v.helper.clock = lambda: capture.deadline
            v.helper._expired()
            assert v.helper.inflight is capture  # Cancellation still owns the slot.
            assert v.helper.authority.call.call_args.args[0] == 'CancelCheckAuthorization'
            v.helper._authorized(v.helper.authority, Variant('', ((True, False, {}),)), capture)
        else:
            # Polkit marks a dismissed challenge as not authorized, challengeable.
            v.helper._authorized(v.helper.authority, Variant('', ((False, case == 'cancelled', {}),)), capture)
    else:
        assert not v.helper.authority.call.called
    v.helper._error.assert_called_once_with(v.message, category)
    assert v.helper.inflight is sentinel and not v.helper._reply.called
    assert not v.effects and not v.reader.effect.called and not v.helper.audit.path.exists()


@pytest.fixture
def mount(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    # Only the unavailable transport is simulated. The shipping helper, B9
    # capture/slot/budget/auth callback and B16 durable writer execute unchanged.
    repository = ModuleType('gi.repository')
    repository.Gio = SimpleNamespace(DBusCallFlags=SimpleNamespace(NONE=0))
    repository.GLib = SimpleNamespace(Variant=Variant, timeout_add=lambda *a: 1,
                                     source_remove=lambda *a: None, Error=RuntimeError,
                                     VariantType=SimpleNamespace(new=lambda s: s))
    monkeypatch.setitem(sys.modules, 'gi', ModuleType('gi'))
    monkeypatch.setitem(sys.modules, 'gi.repository', repository)
    spec = importlib.util.spec_from_file_location('i3a_fixed_helper', Path(__file__).resolve().parents[1] /
                                                 'runtime/remote_access/remote_access_helper.py')
    h = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, h)
    spec.loader.exec_module(h)
    helper = h.RemoteAccessHelper.__new__(h.RemoteAccessHelper)
    helper.lock = threading.RLock()
    helper._invite_lock, helper._lost_invite = threading.Lock(), None
    helper.cursors = {}
    helper.inflight = None
    helper.exit_requested = False
    helper.name_owned = True
    helper.status_lock, helper.status_worker = threading.Lock(), None
    statvfs = os.statvfs
    monkeypatch.setattr(h.os, 'statvfs', lambda path: statvfs(tmp_path / path.lstrip('/')))
    helper.clock = lambda: 100.0
    helper.last_activity = 0
    helper.cancelled = helper.authorization_terminal = False
    helper.timer = 0
    helper.lifecycle_operation = helper.lifecycle_result = None
    helper.refresh_recovery = helper.refresh_observer = None
    helper.release_uid = None
    owner = SimpleNamespace(uid=1000)
    helper.connection = SimpleNamespace(call_sync=Mock(return_value=Variant('', (1000,))))
    monkeypatch.setattr(h, 'bootstrap_owner', lambda uid: owner)
    helper.authority = SimpleNamespace(call=Mock(), call_finish=lambda result: result)
    helper._reply, helper._error = Mock(), Mock()
    helper.audit = h._home_audit.HomeAudit(tmp_path / 'audit.jsonl', uid=os.getuid(), gid=os.getgid())
    effects = []
    token = 'protected-generation-and-operation'
    reader = SimpleNamespace(firewall_status=Mock(return_value='unknown'),
                             current_generation=Mock(side_effect=lambda _: token),
                             setup_status=Mock(return_value={'setup': 'ready'}))
    def effect(step: str, expected: str, remaining: float, **options: Any) -> dict:
        assert helper.inflight is not None and expected == 'protected-generation-and-operation'
        assert 0 < remaining <= 300
        assert json.loads(helper.audit.path.read_text().splitlines()[-1])['stage'] == 'intent'
        effects.append(step)
        return {'outcome': 'in_progress' if step == 'stop' else 'off', 'residue': []}
    reader.effect = Mock(side_effect=effect)
    def refresh_address(expected: str, deadline: float, commit: Any) -> dict:
        assert helper.inflight is not None and expected == token
        assert helper.clock() < deadline <= helper.clock() + 480
        assert json.loads(helper.audit.path.read_text().splitlines()[-1])['stage'] == 'intent'
        commit()
        effects.append('refresh')
        # This fixture represents an acknowledged transport. The native holder
        # and missing-proof tables exercise the real private framing separately.
        return {'outcome': 'complete'}
    reader.refresh_address = Mock(side_effect=refresh_address)
    monkeypatch.setattr(h._helper_generation, 'HomeLifecycleClient', lambda method, uid: reader)
    def revoke(generation: int, deadline: float, commit: Any) -> None:
        assert helper.inflight is not None and generation == 9 and deadline <= 220
        commit()
        effects.append('revoke')
    helper.control = SimpleNamespace(status=lambda: SimpleNamespace(owned=True, release_uid=1000, generation=9),
                                     revoke_all=Mock(side_effect=revoke))
    # Run the actual worker synchronously after the actual auth callback.
    monkeypatch.setattr(h.threading, 'Thread', lambda target, args, **kw: SimpleNamespace(start=lambda: target(*args)))
    message = SimpleNamespace(get_member=lambda: 'Disable', get_sender=lambda: ':1.42',
        get_unix_fd_list=lambda: None, get_interface=lambda: h.INTERFACE, get_signature=lambda: '')
    def admit() -> None:
        helper._dispatch(message)
        capture = helper.inflight
        helper._authorized(helper.authority, Variant('', ((True, False, {}),)), capture)
    def renew() -> None:
        # A distinct synthetic helper sharing external owners. Projection tests
        # explicitly retain their captured invite observation as fixture input.
        nonlocal helper
        assert helper.inflight is None
        helper = copy.copy(helper)
        helper.lock, helper.status_lock = threading.RLock(), threading.Lock()
        helper.exit_requested, helper.name_owned = False, True
        helper.status_worker = None
        helper.lifecycle_operation = helper.lifecycle_result = None
        helper.cancelled = helper.authorization_terminal = False
        helper.timer, helper.last_activity = 0, helper.clock()
        v.helper = helper
    v = SimpleNamespace(h=h, helper=helper, reader=reader, effects=effects, admit=admit,
                        message=message, renew=renew, statvfs=statvfs)
    return v


@pytest.mark.parametrize('schedule', ['immediate', 'after_authorization'])
def test_worker_settles_after_accepted_enable(
        mount: Any, monkeypatch: pytest.MonkeyPatch, schedule: str) -> None:
    v = mount
    queued, completed = [], []
    v.message.get_member = lambda: 'Enable'

    def effect(*args: Any, **kwargs: Any) -> dict:
        assert json.loads(v.helper.audit.path.read_text().splitlines()[-1])['stage'] == 'intent'
        return {'outcome': 'ready', 'residue': []}

    v.reader.effect.side_effect = effect

    def run_worker(target: Any, args: tuple) -> None:
        worker = REAL_THREAD(target=target, args=args, daemon=True)
        worker.start()
        worker.join(timeout=2)
        assert not worker.is_alive(), 'bounded local worker did not return'
        completed.append(True)

    def new_thread(*, target: Any, args: tuple, **kwargs: Any) -> SimpleNamespace:
        def start() -> None:
            assert v.helper.inflight is v.helper.lifecycle_operation.capture
            v.helper._reply.assert_called_once_with(v.message, 'accepted')
            if schedule == 'immediate':
                # A legal scheduling order: run the real worker to return before
                # Thread.start returns to the authorizing callback.
                run_worker(target, args)
            else:
                queued.append((target, args))
        return SimpleNamespace(start=start)

    monkeypatch.setattr(v.h.threading, 'Thread', new_thread)
    v.admit()
    for target, args in queued:
        run_worker(target, args)
    v.helper._reply.assert_called_once_with(v.message, 'accepted')
    print(json.dumps(dict(schedule=schedule, worker_returned=bool(completed),
        slot_released=v.helper.inflight is None, audit_exists=v.helper.audit.path.exists(),
        effect_calls=v.reader.effect.call_count, outcome=v.helper.lifecycle_result['outcome']), sort_keys=True))
    assert completed == [True]
    assert v.helper.inflight is None, 'accepted worker returned but its global slot stayed sealed'
    assert v.helper.lifecycle_result == {'outcome': 'ready', 'residue': []}
    assert v.reader.effect.call_count == 1
    rows = [json.loads(line) for line in v.helper.audit.path.read_text().splitlines()]
    assert [row['stage'] for row in rows] == ['intent', 'outcome']
    v.helper._error.assert_not_called()


@pytest.mark.parametrize('method', PUBLIC_LIFECYCLE)
@pytest.mark.parametrize('granted', [False, True])
def test_lifecycle_settlement_renews_namespace(mount: Any, method: str, granted: bool) -> None:
    """A settled worker drains audit/status before releasing its bus namespace.

    Regression: retain the slot despite a valid refresh settlement, or release
    the bus while audit/status still runs. The mount supplies the same explicit
    acknowledged refresh outcome as its other settled worker stubs; native and
    framing tables separately own that acknowledgement. No production seam.
    """
    v = mount
    v.message.get_member = lambda: method
    events = []
    def bus(*args: Any) -> Variant:
        if args[3] == 'ReleaseName':
            assert args[4].unpack() == (v.h.BUS_NAME,)
            events.append('release')
            return Variant('', (1,))
        return Variant('', (1000,))
    v.helper.connection.call_sync.side_effect = bus
    loop = SimpleNamespace(quit=lambda: events.append('quit'))
    audit_reads = []
    for name in ('intent', 'outcome', 'uncertain'):
        original = getattr(v.helper.audit, name)
        def audit(*args: Any, original: Any = original, **kwargs: Any) -> Any:
            assert v.helper.inflight is not None
            audit_reads.append(True)
            v.helper._idle(loop)
            assert not events  # Neither effects nor B16 settlement have drained.
            return original(*args, **kwargs)
        setattr(v.helper.audit, name, audit)
    v.helper._dispatch(v.message)
    capture = v.helper.inflight
    v.helper._idle(loop)
    assert not events  # Authentication has not settled.
    v.helper._authorized(v.helper.authority, Variant('', ((granted, False, {}),)), capture)
    assert v.helper.inflight is None
    assert bool(audit_reads) is granted
    # Every worker (including refused/uncertain effects), or terminal denial,
    # seals admission. A status worker must still finish before name release.
    v.helper.status_worker = object()
    v.helper._idle(loop)
    assert not events
    calls = v.helper.authority.call.call_count
    reads = v.reader.current_generation.call_count
    before = v.helper.audit.path.read_bytes() if v.helper.audit.path.exists() else None
    v.helper._error.reset_mock()
    for racing in ('Status', 'StatusV2', 'NextDevice', 'ApprovePending', *PUBLIC_LIFECYCLE):
        v.message.get_member = lambda: racing
        v.helper._dispatch(v.message)
        assert v.helper._error.call_args.args == (v.message, 'unavailable')
    assert v.helper.authority.call.call_count == calls
    assert v.reader.current_generation.call_count == reads
    assert (v.helper.audit.path.read_bytes() if v.helper.audit.path.exists() else None) == before
    v.helper.status_worker = None
    v.helper._idle(loop)
    assert events == ['release', 'quit']


SERVICE_PATHS = tuple('/' + parent + '/happyranch-' + service
    for parent in ('var/lib', 'run') for service in ('headscale', 'connector', 'tsnet-sidecar'))


@pytest.mark.parametrize('method', PUBLIC_LIFECYCLE)
@pytest.mark.parametrize('path', SERVICE_PATHS)
@pytest.mark.parametrize('observation', ['readonly', 'unavailable'])
def test_namespace_guard_before_capture(mount: Any, monkeypatch: pytest.MonkeyPatch,
                                        method: str, path: str, observation: str) -> None:
    v = mount
    v.message.get_member = lambda: method
    def statvfs(actual: str) -> Any:
        if actual != path:
            raise FileNotFoundError(actual)
        if observation == 'unavailable':
            raise PermissionError(actual)
        return SimpleNamespace(f_flag=os.ST_RDONLY)
    monkeypatch.setattr(v.h.os, 'statvfs', statvfs)
    v.helper._dispatch(v.message)
    v.helper._error.assert_called_once_with(v.message, 'unavailable')
    assert not v.helper.connection.call_sync.called  # Before UID/capture reads too.
    assert not v.reader.current_generation.called and not v.helper.authority.call.called
    assert not v.effects and not v.reader.effect.called and not v.helper.audit.path.exists()
    loop = SimpleNamespace(quit=Mock())
    v.helper.connection.call_sync.return_value = Variant('', (1,))
    v.helper._idle(loop)
    loop.quit.assert_called_once_with()


def test_late_service_custody_disable_requires_fresh_namespace(
        composition: Any, mount: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v, m = composition, mount
    unit = Path(__file__).resolve().parents[1] / 'packaging/linux/systemd/happyranch-remote-access-helper.service'
    entries = [line.split('=', 1)[1] for line in unit.read_text().splitlines()
               if line.startswith('ReadWritePaths=')]
    def projection() -> tuple[Path, ...]:
        return tuple(v.path(entry.lstrip('-')) for entry in entries
                     if not entry.startswith('-') or v.path(entry[1:]).is_dir())
    writable = projection()
    assert not v.path('/var/lib/happyranch-headscale').exists()
    original_statvfs = m.statvfs
    def statvfs(path: str) -> Any:
        full = v.path(path)
        result = original_statvfs(full)  # Absence is observed, not pre-created.
        return SimpleNamespace(f_flag=result.f_flag if any(full.is_relative_to(p) for p in writable)
                               else os.ST_RDONLY)
    monkeypatch.setattr(m.h.os, 'statvfs', statvfs)
    uid = os.getuid()
    m.helper.connection.call_sync.return_value = Variant('', (uid,))
    monkeypatch.setattr(m.h, 'bootstrap_owner', lambda uid: SimpleNamespace(uid=uid))
    m.reader.current_generation.side_effect = lambda _: v.lifecycle.capture(m.message.get_member(), uid)
    def effect(step: str, expected: str, remaining: float, **options: Any) -> dict:
        return v.lifecycle.dispatch(m.message.get_member(), uid, step, expected,
            deadline=time.monotonic() + remaining, **options)
    m.reader.effect.side_effect = effect
    m.message.get_member = lambda: 'Enable'
    m.admit()
    assert m.helper.lifecycle_result == {'outcome': 'ready', 'residue': []}
    db = v.path('/var/lib/happyranch-headscale/db.sqlite')
    assert db.is_file()
    v.observers.close()
    m.message.get_member = lambda: 'Disable'
    m.helper._error.reset_mock()
    # First the settled Enable instance is sealed; even a racing call refuses.
    m.helper._dispatch(m.message)
    m.helper._error.assert_called_once_with(m.message, 'unavailable')
    m.renew()
    # A hypothetical stale namespace is independently caught before capture.
    calls, reads = m.helper.authority.call.call_count, m.reader.current_generation.call_count
    audit = m.helper.audit.path.read_bytes()
    effects, inventory = m.reader.effect.call_count, staged_inventory(v.fixture)
    m.helper._dispatch(m.message)
    assert m.helper._error.call_args.args == (m.message, 'unavailable')
    assert m.helper.authority.call.call_count == calls and m.reader.current_generation.call_count == reads
    assert m.helper.audit.path.read_bytes() == audit and db.is_file()
    assert m.reader.effect.call_count == effects and not m.helper.control.revoke_all.called
    assert staged_inventory(v.fixture) == inventory
    assert v.receipts.current() is not None and m.helper.inflight is None
    # Model EROFS for unlink/rmdir outside each instance's initial RW projection,
    # as in TASK-17944. The actual B6 cleanup owner executes unchanged.
    writable = projection()
    blocked = []
    unlink, rmdir = os.unlink, os.rmdir
    def remove(original: Any, name: Any, *, dir_fd: Any = None) -> Any:
        parent = Path(os.readlink(f'/proc/self/fd/{dir_fd}')) if dir_fd is not None else Path.cwd()
        full = parent / name
        if full.is_relative_to(v.root) and not any(full.is_relative_to(p) for p in writable):
            blocked.append(full)
            raise OSError(errno.EROFS, 'modeled helper namespace is read-only')
        return original(name, dir_fd=dir_fd)
    m.renew()
    m.helper.control.revoke_all = Mock(side_effect=lambda generation, deadline, commit: commit())
    with monkeypatch.context() as fault:
        fault.setattr(os, 'unlink', lambda name, *, dir_fd=None: remove(unlink, name, dir_fd=dir_fd))
        fault.setattr(os, 'rmdir', lambda name, *, dir_fd=None: remove(rmdir, name, dir_fd=dir_fd))
        m.admit()
    assert not blocked and m.helper.lifecycle_result == {'outcome': 'off', 'residue': []}
    assert not db.exists() and v.receipts.current() is None


@pytest.mark.parametrize('revoke', ['succeeded', 'unavailable', 'changed', 'expired', 'lost_reply'])
@pytest.mark.parametrize('cleanup', ['clean', 'residue', 'failed_stop'])
def test_disable_order_slot_audit_and_r7(mount: Any, revoke: str, cleanup: str) -> None:
    v = mount
    if revoke != 'succeeded':
        def failed(*args: Any) -> None:
            if revoke == 'lost_reply':
                args[-1]()
            raise v.h.Refused('unavailable' if revoke == 'lost_reply' else revoke)
        v.helper.control.revoke_all.side_effect = failed
    original = v.reader.effect.side_effect
    def effect(step: str, *args: Any, **options: Any) -> dict:
        if step == 'cleanup':
            assert options == {'revoke_succeeded': revoke == 'succeeded'}
        result = original(step, *args, **options)
        if cleanup == 'failed_stop' and step == 'stop':
            raise OSError('synthetic lost stop')
        if cleanup == 'residue' and step == 'cleanup':
            result = {'outcome': 'partial_cleanup', 'residue': ['CA staging and B7/B11 evidence']}
        # Second admission refuses while the first call still owns the slot.
        with pytest.raises(v.h.Refused, match='busy'):
            v.helper._start_lifecycle(v.message)
        return result
    v.reader.effect.side_effect = effect
    v.admit()
    assert v.effects == (['revoke'] if revoke == 'succeeded' else []) + (
        ['stop'] if cleanup == 'failed_stop' else ['stop', 'cleanup'])
    complete = revoke == 'succeeded' and cleanup == 'clean'
    assert v.helper.lifecycle_result['outcome'] == ('off' if complete else 'partial_cleanup')
    if revoke != 'succeeded':
        assert any('un-revoked connector trust state' in r for r in v.helper.lifecycle_result['residue'])
    assert v.helper.inflight is None
    rows = [json.loads(line) for line in v.helper.audit.path.read_text().splitlines()]
    assert all(row['stage'] in ('intent', 'outcome', 'uncertain') for row in rows)
    assert [r['component'] for r in rows if r['stage'] == 'intent'] == (
        ['credentials', 'units'] if cleanup == 'failed_stop' else ['credentials', 'units', 'live_state'])
    assert any(r['stage'] == ('uncertain' if revoke == 'lost_reply' else 'outcome') for r in rows)
    assert v.helper.control.revoke_all.call_count == (2 if revoke == 'changed' else 1)


@pytest.mark.parametrize('partial', [False, True])
def test_thr327_disable_terminal_before_slot_release(mount: Any, partial: bool) -> None:
    v, sent = mount, []
    v.message.get_serial = lambda: 17
    v.helper.connection.get_unique_name = lambda: ':1.100'
    def signal(destination: str, path: str, interface: str, member: str, body: Any) -> None:
        assert v.helper.inflight is not None
        sent.append((destination, path, interface, member, json.loads(body.unpack()[0])))
    v.helper.connection.emit_signal = signal
    if partial:
        v.helper.control.revoke_all.side_effect = v.h.Refused('unavailable')
    v.admit()
    frame = dict(method='Disable', correlation=dict(serial=17, owner=':1.100'),
                 outcome='failed' if partial else 'completed')
    if partial:
        frame['category'] = 'partial_cleanup'
    assert sent == [(':1.42', v.h.OBJECT_PATH, v.h.INTERFACE, 'LifecycleCompleted', frame)]
    assert v.helper.inflight is None
    assert v.helper.lifecycle_result['outcome'] == ('partial_cleanup' if partial else 'off')
    assert v.effects == ([] if partial else ['revoke']) + ['stop', 'cleanup']
    assert 'residue' not in frame  # No host paths or private diagnostics on this channel.


@pytest.mark.parametrize('method', ['ReplaceFailed', 'CancelInvite', 'RecoverInvite', 'RetryPolicyRenewal'])
@pytest.mark.parametrize('case', ['complete', 'refused', 'partial_cleanup', 'lost', 'late', 'disconnect'])
def test_thr327_cli_lifecycle_terminal_before_slot_release(
        mount: Any, monkeypatch: pytest.MonkeyPatch, method: str, case: str) -> None:
    v = mount
    v.message.get_member = lambda: method
    v.message.get_serial = lambda: 17
    v.helper.connection.get_unique_name = lambda: ':1.100'
    sent, order = [], []
    def signal(destination: str, path: str, interface: str, member: str, body: Any) -> None:
        assert v.helper.inflight is not None
        sent.append((destination, path, interface, member, json.loads(body.unpack()[0])))
        order.append('signal')
    v.helper.connection.emit_signal = signal
    context = SimpleNamespace(push_thread_default=lambda: None, pop_thread_default=lambda: None)
    v.h.GLib.MainContext = SimpleNamespace(new=lambda: context)
    v.h.GLib.MainLoop = SimpleNamespace(new=lambda *a: SimpleNamespace(run=lambda: None, quit=lambda: None))
    v.h.GLib.timeout_source_new = lambda *a: SimpleNamespace(set_callback=lambda *a: None,
        attach=lambda *a: None, destroy=lambda: None)
    v.h.Gio.Cancellable = lambda: SimpleNamespace(cancel=lambda: None)
    v.helper.connection.flush_finish = lambda _: order.append('flush')
    v.helper.connection.flush = lambda cancel, callback, data: callback(v.helper.connection, None, data)
    release = v.helper.release
    def released(capture: Any) -> None:
        if v.helper.inflight is capture:
            order.append('release')
        release(capture)
    v.helper.release = released
    def result(*args: Any, **kwargs: Any) -> dict:
        assert v.helper.inflight is not None
        assert json.loads(v.helper.audit.path.read_text().splitlines()[-1])['stage'] == 'intent'
        if case == 'lost':
            raise OSError('synthetic lost child reply /private/path')
        if case == 'late':
            deadline = v.helper.lifecycle_operation.budget.deadline
            v.helper.clock = v.helper.lifecycle_operation.budget.clock = lambda: deadline
        if case == 'disconnect':
            v.helper.cancelled = True
        if method == 'ReplaceFailed':
            return dict(outcome='off' if case == 'complete' else 'failed' if case == 'refused'
                        else 'partial_cleanup' if case == 'partial_cleanup' else 'off', residue=[])
        outcome = case if case in ('refused', 'partial_cleanup') else 'complete'
        if method == 'RetryPolicyRenewal':
            return dict(outcome='refused' if outcome == 'partial_cleanup' else outcome)
        return dict(outcome=outcome, invite='cancelled', cleanup='complete')
    v.reader.effect.side_effect = result
    v.reader.recover_invite = Mock(side_effect=result)
    v.reader.retry_policy = Mock(side_effect=result)
    v.admit()
    v.helper._reply.assert_called_once_with(v.message, 'accepted')
    assert v.helper.inflight is None and order[-1] == 'release'
    if case in ('late', 'disconnect'):
        assert sent == []
        return
    frame = dict(method=method, correlation=dict(serial=17, owner=':1.100'),
                 outcome='completed' if case == 'complete' else 'failed')
    if case != 'complete':
        frame['category'] = ('uncertain' if case == 'lost' else
            'failed' if method == 'ReplaceFailed' and case == 'refused' else
            'refused' if method == 'RetryPolicyRenewal' else case)
    assert sent == [(':1.42', v.h.OBJECT_PATH, v.h.INTERFACE, 'LifecycleCompleted', frame)]
    assert order == ['signal', 'flush', 'release']


@pytest.mark.parametrize('change', ['generation', 'operation', 'uid', 'owner', 'denied', 'deadline'])
def test_native_capture_action_and_cas_before_effect(mount: Any, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    v = mount
    v.helper._start_lifecycle(v.message)
    capture = v.helper.inflight
    call = v.helper.authority.call.call_args
    assert call.args[0] == 'CheckAuthorization'
    subject, action, details, flags, cancellation = call.args[1].unpack()
    assert subject[0] == 'system-bus-name' and subject[1]['name'].unpack() == ':1.42'
    assert action == 'ai.happyranch.remote-access.disable' and flags == 1 and cancellation
    if change in ('generation', 'operation'):
        v.reader.current_generation.side_effect = lambda _: change
    elif change == 'uid':
        v.helper.connection.call_sync.return_value = Variant('', (1001,))
    elif change == 'owner':
        monkeypatch.setattr(v.h, 'bootstrap_owner', lambda _: object())
    elif change == 'deadline':
        v.helper.clock = lambda: capture.deadline
    v.helper._authorized(v.helper.authority, Variant('', ((change != 'denied', False, {}),)), capture)
    assert not v.effects and not v.reader.effect.called
    assert not v.helper.audit.path.exists() and v.helper.inflight is None
    assert v.helper._error.called and not v.helper._reply.called


@pytest.mark.parametrize('method,step,outcome,setup', [('Enable', 'enable', 'ready', 'ready'),
    ('Enable', 'enable', 'prepared', 'in_progress'), ('ReplaceFailed', 'replace', 'off', 'off'),
    ('Enable', 'enable', 'ready', 'uncertain')])
def test_lifecycle_public_mount_fresh_auth_and_audit(
        mount: Any, method: str, step: str, outcome: str, setup: str) -> None:
    v = mount
    v.message.get_member = lambda: method
    def effect(actual: str, expected: str, remaining: float) -> dict:
        assert actual == step and 0 < remaining <= 480 and v.helper.inflight
        assert json.loads(v.helper.audit.path.read_text().splitlines()[-1])['event'] == 'activation'
        return {'outcome': outcome, 'residue': []}
    v.reader.effect.side_effect = effect
    if setup == 'uncertain':
        original = v.helper.audit.outcome
        def late_audit(*args: Any) -> None:
            original(*args)
            deadline = v.helper.lifecycle_operation.budget.deadline
            v.helper.clock = v.helper.lifecycle_operation.budget.clock = lambda: deadline
        v.helper.audit.outcome = late_audit
    for _ in range(2):
        v.admit()
        assert v.helper.lifecycle_result == ({'outcome': setup, 'residue': [], 'firewallWarning': 'unverified'}
                                             if setup == 'uncertain' else {'outcome': setup, 'residue': []})
        assert v.helper.inflight is None
        v.renew()
    assert [row['outcome'] for row in map(json.loads, v.helper.audit.path.read_text().splitlines())
            if row['stage'] == 'outcome'] == ['succeeded', 'succeeded']
    assert v.helper.authority.call.call_count == 2
    assert v.helper.authority.call.call_args.args[1].unpack()[1] == (
        'ai.happyranch.remote-access.' + v.h.LIFECYCLE_ACTIONS[method])
    assert not v.helper._error.called


def test_auth_loss_retains_slot_until_terminal_ack(mount: Any) -> None:
    v = mount
    v.helper._start_lifecycle(v.message)
    capture = v.helper.inflight
    v.helper.authority.call_finish = Mock(side_effect=OSError('transport loss'))
    v.helper._authorized(v.helper.authority, None, capture)
    assert v.helper.inflight is capture and v.helper.cancelled and not v.effects
    assert v.helper.authority.call.call_args.args[0] == 'CancelCheckAuthorization'
    v.helper.authority.call_finish = lambda _: Variant('', ())
    v.helper._cancelled(v.helper.authority, None, capture)
    assert v.helper.inflight is None


@pytest.mark.parametrize('settlement', ['lock_contended', 'complete_raises'])
def test_thr327_returned_worker_does_not_seal_slot(
        mount: Any, monkeypatch: pytest.MonkeyPatch, settlement: str) -> None:
    v = mount
    v.message.get_member = lambda: 'ReplaceFailed'
    def effect(*args: Any, **kwargs: Any) -> dict:
        assert v.helper.inflight is not None
        assert json.loads(v.helper.audit.path.read_text().splitlines()[-1])['stage'] == 'intent'
        return {'outcome': 'off', 'residue': []}
    v.reader.effect.side_effect = effect
    queued = []
    monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args, **kw:
                        SimpleNamespace(start=lambda: queued.append((target, args))))
    v.admit()
    operation = v.helper.lifecycle_operation
    finished, held, release = threading.Event(), threading.Event(), threading.Event()
    step = operation.run_step

    def run_step(execute: Any) -> Any:
        result = step(execute)
        if settlement == 'lock_contended':
            finished.set()
            assert held.wait(2), 'test lock holder did not reach settlement boundary'
        return result

    operation.run_step = run_step
    if settlement == 'complete_raises':
        operation.complete = Mock(side_effect=RuntimeError('synthetic settlement failure'))

    def hold() -> None:
        assert finished.wait(2), 'worker did not finish its audited effect'
        with v.helper.lock:
            held.set()
            assert release.wait(2), 'test lock holder was not released'

    holder = REAL_THREAD(target=hold) if settlement == 'lock_contended' else None
    if holder is not None:
        holder.start()
    worker = REAL_THREAD(target=queued[0][0], args=queued[0][1])
    worker.start()
    try:
        if holder is not None:
            assert held.wait(2)
        worker.join(.05)
    finally:
        release.set()
        if holder is not None:
            holder.join(2)
        worker.join(2)
    assert not worker.is_alive()
    print(json.dumps(dict(settlement=settlement, worker_returned=True,
        slot_released=v.helper.inflight is None, exit_requested=v.helper.exit_requested,
        outcome=v.helper.lifecycle_result), sort_keys=True))
    assert v.helper.inflight is None, 'terminated lifecycle worker left permanent busy'
    assert v.helper.exit_requested, 'terminated lifecycle helper did not seal admission for exit'


@pytest.mark.parametrize('case', ['complete', 'refused', 'lost', 'audit_late', 'validation_late', 'denied', 'uid'])
def test_retry_policy_public_auth_slot_audit_deadline(mount: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = mount
    v.message.get_member = lambda: 'RetryPolicyRenewal'
    def renew(expected: str, deadline: float, commit: Any) -> dict:
        assert expected == 'protected-generation-and-operation' and deadline == 220
        assert v.helper.inflight and json.loads(v.helper.audit.path.read_text().splitlines()[-1])['event'] == 'policy_renew'
        with pytest.raises(v.h.Refused, match='busy'):
            v.helper._start_lifecycle(v.message)
        commit()
        if case == 'lost':
            raise OSError('synthetic lost child reply')
        return {'outcome': 'refused' if case == 'refused' else 'complete'}
    v.reader.retry_policy = Mock(side_effect=renew)
    v.helper._dispatch(v.message)
    capture = v.helper.inflight
    subject, action, _, flags, _ = v.helper.authority.call.call_args.args[1].unpack()
    assert subject[1]['name'].unpack() == ':1.42'
    assert action == 'ai.happyranch.remote-access.retry-policy-renewal' and flags == 1
    assert v.helper.lifecycle_operation.budget.deadline == 220
    outcome = v.helper.audit.outcome
    def settle(*args: Any) -> None:
        assert v.helper.inflight is capture
        outcome(*args)
        if case == 'audit_late':
            v.helper.lifecycle_operation.budget.clock = lambda: 220
        if case == 'validation_late':
            def late(_: float) -> str:
                v.helper.lifecycle_operation.budget.clock = lambda: 220
                return 'protected-generation-and-operation'
            v.reader.current_generation.side_effect = late
    v.helper.audit.outcome = settle
    if case == 'uid':
        v.helper.connection.call_sync.return_value = Variant('', (1001,))
    v.helper._authorized(v.helper.authority, Variant('', ((case != 'denied', False, {}),)), capture)
    assert v.helper.inflight is None
    if case in ('denied', 'uid'):
        assert not v.reader.retry_policy.called and not v.helper.audit.path.exists()
        assert v.helper._error.called and not v.helper._reply.called
        return
    expected = 'complete' if case == 'complete' else 'refused' if case == 'refused' else 'uncertain'
    assert v.helper.lifecycle_result == {'outcome': expected}
    assert v.helper._reply.call_count == 1  # Original accepted reply only.
    rows = list(map(json.loads, v.helper.audit.path.read_text().splitlines()))
    assert rows[0]['stage'] == 'intent' and rows[0]['event'] == 'policy_renew'
    assert rows[-1]['stage'] == ('uncertain' if expected == 'uncertain' else 'outcome')
    assert not v.helper.control.revoke_all.called and not v.reader.effect.called


@pytest.mark.parametrize('case', ['valid', 'drift', 'malformed'])
def test_disable_policy_journal_recovery_before_stop(renewal_fixture: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = renewal_fixture
    folder, journal = renewal_intent(v, monkeypatch)
    put_pair(v.root)
    if case == 'drift':
        (folder / 'policy.json').write_bytes(b'{}')
    if case == 'malformed':
        (folder / 'install-transaction.json').write_bytes(b'{"format":"policy-renewal@1"}')
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    events = []
    # Native service transport and downstream B6 custody have their own venue.
    # The real P1 recovery/flock/files execute here before the legacy stop seam.
    v.installer.manager = SimpleNamespace(
        show_properties=lambda name, keys: dict(LoadState='not-found', FragmentPath='', DropInPaths='',
            NeedDaemonReload='no', ActiveState='inactive', SubState='dead', MainPID='0', ControlPID='0', ControlGroup='', Job=''),
        disable=lambda name: events.append(('disable', name)))
    def stop(*, disabling: bool = False) -> None:
        assert disabling is True
        events.append('legacy-stop')
        assert (folder / 'install-transaction.json').exists() is (case != 'valid')
        raise RuntimeError('stop at existing downstream seam')
    monkeypatch.setattr(v.installer, 'stop_and_confirm', stop)
    lifecycle = backend.HelperLifecycleBackend(v.installer)
    expected = lifecycle.capture('Disable', 1000)
    result = lifecycle.dispatch('Disable', 1000, 'stop', expected)
    assert result['outcome'] == 'partial_cleanup'
    assert 'owned remote units: stop unconfirmed' in result['residue']
    assert events[-1] == 'legacy-stop'
    if case == 'valid':
        record = json.loads(journal)
        assert all(hashlib.sha256((folder / name).read_bytes()).hexdigest() == entry['new_sha256']
                   for name, entry in record['files'].items())
    else:
        assert '/etc/happyranch/install-transaction.json' in result['residue']
        assert {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} == before


@pytest.mark.parametrize('case', ['complete', 'changed_under_lock'])
def test_retry_policy_child_uses_real_fresh_renewal(renewal_fixture: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = renewal_fixture
    folder, now = renewal_setup(v, monkeypatch)
    policy = json.loads((folder / 'policy.json').read_bytes())
    from datetime import timedelta
    policy['issued_at'] = (now - timedelta(seconds=3600)).isoformat()
    raw = json.dumps(policy, sort_keys=True).encode()
    (folder / 'policy.json').write_bytes(raw)
    provision = json.loads((folder / 'provision.json').read_bytes())
    provision['digests']['policy.json'] = hashlib.sha256(raw).hexdigest()
    (folder / 'provision.json').write_bytes(json.dumps(provision, sort_keys=True).encode())
    put_pair(v.root)
    lifecycle = backend.HelperLifecycleBackend(v.installer)
    expected = lifecycle.capture('RetryPolicyRenewal', 1000)
    before = (folder / 'policy.json').read_bytes(), (folder / 'provision.json').read_bytes()
    if case == 'changed_under_lock':
        from runtime.remote_access.home_activation_txn import HomeActivationTransactionStore
        original = HomeActivationTransactionStore.locked
        @contextmanager
        def changed(store: Any, *, wait: float = 0.0) -> Any:
            assert wait == 0.0
            with original(store, wait=wait) as directory:
                updated = receipt_record('ready')
                updated['operation_id'] = 'e' * 32
                put(v.root, RECEIPT, encoded(updated))
                yield directory
        monkeypatch.setattr(HomeActivationTransactionStore, 'locked', changed)
        with pytest.raises(backend.ActivationRefused):
            lifecycle.dispatch('RetryPolicyRenewal', 1000, 'renew', expected,
                deadline=time.monotonic() + 100, before_commit=lambda: None)
        assert ((folder / 'policy.json').read_bytes(), (folder / 'provision.json').read_bytes()) == before
        return
    live = []
    result = lifecycle.dispatch('RetryPolicyRenewal', 1000, 'renew', expected,
        deadline=time.monotonic() + 100, before_commit=lambda: live.append(True))
    assert result == {'outcome': 'complete'} and live
    renewed = json.loads((folder / 'policy.json').read_bytes())
    assert renewed['issued_at'] == now.isoformat() and renewed['revision'] == policy['revision'] + 1
    assert not v.manager.calls and not (folder / 'install-transaction.json').exists()


@pytest.mark.parametrize('case,state', [('current', 'current'), ('expired', 'expired'),
    ('timer_stopped', 'renewal_failed'), ('service_failed', 'renewal_failed'),
    ('renewing', 'renewing'), ('journal', 'uncertain')])
def test_policy_status_existing_dimension(renewal_fixture: Any, monkeypatch: pytest.MonkeyPatch,
                                         case: str, state: str) -> None:
    from datetime import datetime, timedelta, timezone
    v = renewal_fixture
    folder, _ = renewal_setup(v, monkeypatch)
    if case == 'journal':
        (folder / 'install-transaction.json').write_bytes(b'{"format":"policy-renewal@1"}')
        (folder / 'install-transaction.json').chmod(0o600)
    if case == 'expired':
        raw = json.loads((folder / 'policy.json').read_bytes())
        raw['issued_at'] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        policy = json.dumps(raw).encode()
        (folder / 'policy.json').write_bytes(policy)
        record = json.loads((folder / 'provision.json').read_bytes())
        record['digests']['policy.json'] = hashlib.sha256(policy).hexdigest()
        (folder / 'provision.json').write_bytes(json.dumps(record).encode())
    def properties(name: str, keys: tuple) -> dict:
        if name.endswith('.timer'):
            return dict(ActiveState='inactive' if case == 'timer_stopped' else 'active',
                        SubState='waiting', UnitFileState='enabled')
        return dict(ActiveState='activating' if case == 'renewing' else 'inactive',
                    SubState='dead', Result='exit-code' if case == 'service_failed' else 'success')
    v.installer.manager = SimpleNamespace(show_properties=properties)
    assert backend.HelperLifecycleBackend(v.installer).policy_status(1000) == {'policy': state}


@pytest.mark.parametrize('residue', ['/etc/happyranch/install-transaction.json',
    '/etc/systemd/system/happyranch-managed.target.wants/happyranch-remote-access-policy-renew.timer',
    'happyranch-remote-access-policy-renew.service: quiescence unconfirmed'])
def test_disable_named_policy_residue_prevents_b6(mount: Any, residue: str) -> None:
    original = mount.reader.effect.side_effect
    def effect(step: str, *args: Any, **kwargs: Any) -> dict:
        result = original(step, *args, **kwargs)
        return {'outcome': 'partial_cleanup', 'residue': [residue]} if step == 'stop' else result
    mount.reader.effect.side_effect = effect
    mount.admit()
    assert mount.effects == ['revoke', 'stop']
    assert mount.helper.lifecycle_result == {'outcome': 'partial_cleanup', 'residue': [residue]}


@pytest.mark.parametrize('revoked', [True, False])
def test_backend_expectations_come_from_protected_store(store: Any, revoked: bool,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    put_pair(store._io.root)
    io = store._io
    io.layout = 'deb'
    io.manager = SimpleNamespace(show_properties=lambda name, keys: dict(
        ActiveState='inactive', SubState='dead', Job='', MainPID='0', ControlPID='0', ControlGroup=''))
    lifecycle = backend.HelperLifecycleBackend(io)
    expected = lifecycle.capture('Disable', 1000)
    io.cleanup_headscale = Mock(return_value={'state': 'removed'})
    from runtime.remote_access.helper_generation import HomeLifecycleClient
    from runtime.remote_access import helper_generation
    def child(command: Any, *, input: bytes, **kwargs: Any) -> Any:
        request = json.loads(input)
        assert request.pop('deadline') > time.monotonic()
        assert request['revoke_succeeded'] is revoked
        with backend._admitted_operation(request):
            result = lifecycle.dispatch(**request)
        return SimpleNamespace(returncode=0, stdout=json.dumps(result).encode())
    monkeypatch.setattr(helper_generation.subprocess, 'run', child)
    client = HomeLifecycleClient('Disable', 1000)
    client.activation = activation_tuple(io.root)
    assert client.effect('cleanup', expected, 30,
        revoke_succeeded=revoked) == {'outcome': 'off', 'residue': []}
    assert io.cleanup_headscale.call_args.kwargs == dict(expected_release_uid=1000, expected_home_id='home',
        expected_control_plane_id='control', expected_connector_id='connector', expected_generation=7,
        expected_operation_id='b' * 32, revoke_succeeded=revoked)
    updated = receipt_record('ready')
    updated['operation_id'] = 'e' * 32
    put(io.root, RECEIPT, encoded(updated))
    io.cleanup_headscale.reset_mock()
    with pytest.raises(backend.ActivationRefused):
        lifecycle.dispatch('Disable', 1000, 'cleanup', expected)
    assert not io.cleanup_headscale.called


@pytest.mark.parametrize('case', ['complete', 'failed-revoke', 'unsafe-minter'])
def test_mounted_disable_real_b6_result(mount: Any, custody: Any, monkeypatch: pytest.MonkeyPatch,
                                       capsys: Any, case: str) -> None:
    activation, _ = b6_setup(custody, monkeypatch, capsys, staging=True)
    minters = b6_minters(custody.root)
    from runtime.remote_access.installer import _HOME_STATE_MEMBERS
    for path in _HOME_STATE_MEMBERS:
        target = custody.root / path.lstrip('/')
        target.parent.mkdir(mode=0o700, exist_ok=True)
        target.write_bytes(b'synthetic state')
        target.chmod(0o600)
    if case == 'unsafe-minter':
        (minters / 'happyranch-invite' / 'unknown').touch(mode=0o600)
    if case == 'failed-revoke':
        mount.helper.control.revoke_all.side_effect = mount.h.Refused('unavailable')
    lifecycle = backend.HelperLifecycleBackend(custody.installer)
    mount.reader.current_generation.side_effect = lambda remaining: lifecycle.capture('Disable', 1000)
    def effect(step: str, expected: str, remaining: float, **options: Any) -> dict:
        if step == 'stop':
            # Native systemd transport is already synthetic in this venue.
            custody.installer._confirm_quiescent()
            custody.installer._headscale_stopped()
            return {'outcome': 'in_progress', 'residue': []}
        return lifecycle.dispatch('Disable', 1000, step, expected, **options)
    mount.reader.effect.side_effect = effect
    mount.admit()
    assert mount.helper.lifecycle_result['outcome'] == ('off' if case == 'complete' else 'partial_cleanup')
    assert mount.helper.inflight is None
    if case == 'complete':
        assert not activation.exists() and not minters.exists()
        assert all(not (custody.root / p.lstrip('/')).exists() for p in _HOME_STATE_MEMBERS)
    else:
        assert activation.exists() and minters.exists()
        if case == 'failed-revoke':
            assert all((custody.root / p.lstrip('/')).exists() for p in _HOME_STATE_MEMBERS)


def test_replacement_binds_inventory_before_auth_and_uses_captured_uid(store: Any) -> None:
    io = store._io
    io.replacement_inventory = Mock(return_value=SimpleNamespace(
        journal_generation=None, inventory_generation='a' * 64,
        installation=SimpleNamespace(state='known-failed-or-partial')))
    io.begin_replacement = Mock()
    lifecycle = backend.HelperLifecycleBackend(io)
    expected = lifecycle.capture('ReplaceFailed', 1000)
    lifecycle.dispatch('ReplaceFailed', 1000, 'replace', expected)
    io.begin_replacement.assert_called_once_with(expected_release_uid=1000, expected_generation='a' * 64)
    io.begin_replacement.reset_mock()
    io.replacement_inventory.return_value.inventory_generation = 'b' * 64
    with pytest.raises(backend.ActivationRefused):
        lifecycle.dispatch('ReplaceFailed', 1000, 'replace', expected)
    assert not io.begin_replacement.called


@pytest.mark.parametrize('revoked', [True, False])
@pytest.mark.parametrize('case', ['link', 'journal', 'service'])
def test_disable_real_backend_residue_still_attempts_owned_stops(
    mount: Any, custody: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any, case: str, revoked: bool,
) -> None:
    activation, _ = b6_setup(custody, monkeypatch, capsys, live=False, staging=True)
    io = custody.installer
    link = custody.root / 'etc/systemd/system/happyranch-managed.target.wants/happyranch-remote-access-policy-renew.timer'
    if case == 'link':
        link.symlink_to('/usr/lib/systemd/system/happyranch-remote-access-policy-renew.timer')
    journal = custody.root / 'etc/happyranch/install-transaction.json'
    if case == 'journal':
        journal.write_bytes(b'{"format":"policy-renewal@1"}')
        journal.chmod(0o600)
    original = io.manager._run
    def run(args, **kwargs):
        if args[0] == 'systemctl' and args[2:] == ['happyranch-remote-access-policy-renew.timer']:
            custody.calls.append(args)
            return 0, ''  # The manager failed to remove the timer link.
        if args[:2] == ['systemctl', 'show'] and args[2].startswith('happyranch-remote-access-policy-renew.'):
            custody.calls.append(args)
            values = dict(LoadState='loaded', FragmentPath=str(custody.root / 'usr/lib/systemd/system' / args[2]),
                          DropInPaths='', ActiveState='active' if case == 'service' and args[2].endswith('.service') else 'inactive',
                          SubState='dead', MainPID='0', ControlPID='0', ControlGroup='', Job='')
            return 0, '\n'.join(f'{key}={values[key]}' for key in
                (arg.split('=', 1)[1] for arg in args if arg.startswith('--property=')))
        return original(args, **kwargs)
    io.manager._run = run
    io.stop_and_confirm = Mock(wraps=io.stop_and_confirm)
    io.cleanup_headscale = Mock(wraps=io.cleanup_headscale)
    lifecycle = backend.HelperLifecycleBackend(io)
    mount.reader.current_generation.side_effect = lambda _: lifecycle.capture('Disable', 1000)
    mount.reader.effect.side_effect = lambda step, expected, remaining, **kw: lifecycle.dispatch(
        'Disable', 1000, step, expected, **kw)
    if not revoked:
        mount.helper.control.revoke_all.side_effect = mount.h.Refused('unavailable')
    mount.admit()
    io.stop_and_confirm.assert_called_once_with(disabling=True)
    assert ['systemctl', 'stop', 'happyranch-headscale.service'] in custody.calls
    assert not io.cleanup_headscale.called and activation.exists()
    result = mount.helper.lifecycle_result
    assert result['outcome'] == 'partial_cleanup'
    if case == 'link':
        assert link.is_symlink() and '/' + str(link.relative_to(custody.root)) in result['residue']
    if case == 'journal':
        assert journal.read_bytes() == b'{"format":"policy-renewal@1"}'
        assert '/etc/happyranch/install-transaction.json' in result['residue']
    if case == 'service':
        assert 'happyranch-remote-access-policy-renew.service: quiescence unconfirmed' in result['residue']
    if not revoked:
        assert 'un-revoked connector trust state and persisted sidecar state' in result['residue']


@pytest.mark.parametrize('case', ['complete', 'timer', 'service', 'link'])
def test_stop_includes_headscale_and_disables_only_owned_units(store: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    from runtime.remote_access import home_unit_gate
    put_pair(store._io.root)
    io = store._io
    events = []
    def stop(*, disabling: bool = False) -> None:
        assert disabling is True
        events.append('stop-owned')
    io.stop_and_confirm = stop
    io.inventory = lambda: SimpleNamespace(state='owned-activated')
    io._confirm_quiescent = lambda: events.append('confirm-owned')
    io._headscale_receipt = lambda: {}
    io._headscale_cleanup_identity = lambda _: None
    io._headscale_owner = (1234, 1234)
    io._headscale_stopped = lambda: events.append('confirm-headscale')
    monkeypatch.setattr(home_unit_gate.HomeUnitGate, 'inspect', lambda _: events.append('inspect-custody'))
    link = io.root / 'etc/systemd/system/happyranch-managed.target.wants/happyranch-remote-access-policy-renew.timer'
    link.parent.mkdir(parents=True, exist_ok=True)
    for directory in (link.parent, link.parent.parent, link.parent.parent.parent):
        directory.chmod(0o755)
    link.symlink_to('/usr/lib/systemd/system/happyranch-remote-access-policy-renew.timer')
    def properties(name: str, keys: tuple) -> dict:
        renewal = name.startswith('happyranch-remote-access-policy-renew.')
        return dict(LoadState='loaded', DropInPaths='',
            FragmentPath=str(io.root / ('usr/lib/systemd/system' if renewal else 'etc/systemd/system') / name),
            ActiveState='active' if (case == 'timer' and name.endswith('.timer') or
                case == 'service' and name.endswith('policy-renew.service')) else 'inactive',
            SubState='dead', Job='', MainPID='0', ControlPID='0', ControlGroup='')
    def disable(name: str) -> None:
        events.append(('disable', name))
        if name.endswith('.timer') and case != 'link':
            link.unlink()
    io.manager = SimpleNamespace(show_properties=properties,
        stop=lambda name, **kw: events.append(('stop', name)),
        disable=disable)
    lifecycle = backend.HelperLifecycleBackend(io)
    result = lifecycle.dispatch('Disable', 1000, 'stop', lifecycle.capture('Disable', 1000))
    assert events[:3] == [('stop', 'happyranch-remote-access-policy-renew.timer'),
        ('stop', 'happyranch-remote-access-policy-renew.service'), ('disable', 'happyranch-remote-access-policy-renew.timer')]
    if case != 'complete':
        assert result['outcome'] == 'partial_cleanup' and result['residue']
        assert any('policy-renew.' in item for item in result['residue']) and 'stop-owned' in events
        assert ('stop', 'happyranch-headscale.service') in events
        return
    assert result == {'outcome': 'in_progress', 'residue': []} and not link.exists() and not link.is_symlink()
    assert events[3:7] == ['stop-owned', 'inspect-custody', ('stop', 'happyranch-headscale.service'), 'confirm-headscale']
    assert [item[1] for item in events if isinstance(item, tuple) and item[0] == 'disable'] == [
        'happyranch-remote-access-policy-renew.timer', 'happyranch-managed.target', 'happyranch-connector.service', 'happyranch-tsnet-sidecar.service',
        'happyranch-release-verifier.socket']
    assert events[-2:] == ['confirm-owned', 'confirm-headscale']


@pytest.mark.parametrize('boundary', ['intent', 'effect_return', 'disconnect'])
def test_lifecycle_failed_settlement_never_reports_success_or_releases_early(mount: Any, boundary: str) -> None:
    v = mount
    if boundary == 'intent':
        v.helper.audit.intent = Mock(side_effect=OSError('synthetic audit unavailable'))
    else:
        original = v.reader.effect.side_effect
        def effect(step: str, *args: Any) -> dict:
            result = original(step, *args)
            if boundary == 'effect_return':
                v.helper.clock = lambda: 1000.0
                v.helper.lifecycle_operation.budget.clock = v.helper.clock
            else:
                capture = v.helper.inflight
                v.helper._cancel('disconnected')
                assert v.helper.inflight is capture  # Worker retains ownership.
                v.helper.connection.call_sync.side_effect = OSError('sender disconnected')
            return result
        v.reader.effect.side_effect = effect
    v.admit()
    assert v.helper.lifecycle_result['outcome'] == 'partial_cleanup'
    if boundary == 'intent':
        assert not v.effects
    assert v.helper.inflight is None
    assert v.helper._reply.call_count == 1  # No second reply on worker disconnect.


@pytest.fixture
def invite_mount(mount: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from runtime.remote_access import helper_invite_backend as b
    from scripts.test_invite_recovery import issued
    from scripts.test_home_minter import setup, key_record
    v = mount
    issuer, original, _, trust, _, _, control, _, _ = issued(tmp_path)
    destination = tmp_path / b.HOME_ISSUER
    destination.parent.mkdir(parents=True)
    for parent in (tmp_path / 'var', tmp_path / 'var/lib', destination.parent):
        parent.chmod(0o700 if parent == destination.parent else 0o755)
    issuer._state_dir.rename(destination)
    issuer._state_dir = destination
    locked, admin, _, _, events = setup()
    admin.keys = (key_record(key=original.key),)
    held = []
    @contextmanager
    def lock() -> Any:
        held.append(True)
        try:
            yield locked
        finally:
            held.pop()
            if getattr(v, 'lock_exit_failure', False):
                raise OSError('synthetic lost settlement')
    monkeypatch.setattr(b.home_admin, '_locked', lock)
    v.helper.clock = time.monotonic
    token = dict(uid=1000, generation=7, operation='b' * 32, configuration='c' * 64, ca='d' * 64)
    (tmp_path / 'etc/happyranch').mkdir(parents=True, exist_ok=True)
    for parent in (tmp_path / 'etc', tmp_path / 'etc/happyranch'):
        parent.chmod(0o755)
    child = b.HelperInviteBackend(backend.ManagedInstaller(root=tmp_path, root_owner=(os.getuid(), os.getgid())))
    monkeypatch.setattr(child, '_config', lambda uid: (token, issuer._config))
    control.status = Mock(side_effect=lambda: SimpleNamespace(owned=True, release_uid=1000,
                                                            generation=trust.snapshot()[1]))
    monkeypatch.setattr(b, 'ControlClient', lambda: control)
    v.reader.current_generation.side_effect = lambda _: child.capture(1000)
    def recover(expected: str, deadline: float, commit: Any) -> dict:
        assert v.helper.inflight and deadline == v.helper.lifecycle_operation.budget.deadline
        assert 0 < deadline - v.helper.clock() <= 120
        rows = list(map(json.loads, v.helper.audit.path.read_text().splitlines()))
        assert rows[-1]['stage'] == 'intent'
        with pytest.raises(v.h.Refused, match='busy'):
            v.helper._start_lifecycle(v.message)
        return child.dispatch(v.message.get_member(), 1000, 'recover', expected,
                              deadline=deadline, before_commit=commit)
    v.reader.recover_invite = Mock(side_effect=recover)
    original_list = admin.list_pre_auth_keys
    def list_keys(**kw: Any) -> tuple:
        assert held and trust.load().invite_record is None
        with issuer._recovery_record() as (_, current):
            assert current['outcome'] == 'uncertain', 'journal flock released before minter'
        return original_list(**kw)
    admin.list_pre_auth_keys = list_keys
    v.issuer, v.original, v.trust, v.control = issuer, original, trust, control
    v.admin, v.events, v.child, v.token = admin, events, child, token
    v.journal = destination / 'invite-issuer.json'
    v.record = lambda: json.loads(v.journal.read_bytes())
    return v


@pytest.mark.parametrize('method', ['CancelInvite', 'RecoverInvite'])
@pytest.mark.parametrize('case', ['complete', 'absent', 'minter', 'ipc', 'lost_reply', 'journal_busy', 'late', 'audit_late', 'connector_uid', 'lock_exit'])
def test_invite_mount_current_operation_and_audit(invite_mount: Any, monkeypatch: pytest.MonkeyPatch,
                                                method: str, case: str) -> None:
    v = invite_mount
    v.message.get_member = lambda: method
    initial = v.record()
    lock = None
    if case == 'absent':
        v.journal.unlink()
        v.control.status.side_effect = OSError('connector unavailable')
    elif case in ('ipc', 'lost_reply'):
        original = v.control.invalidate_invite
        def fail(*args: Any) -> None:
            if case == 'lost_reply':
                original(*args)
            raise OSError('synthetic lost IPC')
        v.control.invalidate_invite = fail
    elif case == 'minter':
        v.admin.ignore_expire = True
    elif case == 'journal_busy':
        lock = (v.journal.parent / 'invite-issuer.lock').open('rb')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    elif case == 'connector_uid':
        v.control.status.side_effect = lambda: SimpleNamespace(owned=True, release_uid=1001, generation=9)
    elif case == 'lock_exit':
        v.lock_exit_failure = True
    elif case == 'late':
        original = v.reader.recover_invite.side_effect
        def late(*args: Any) -> dict:
            result = original(*args)
            v.helper.clock = v.helper.lifecycle_operation.budget.clock = lambda: args[1]
            return result
        v.reader.recover_invite.side_effect = late
    elif case == 'audit_late':
        original = v.helper.audit.outcome
        def audit_late(*args: Any) -> None:
            assert v.helper.inflight is not None
            original(*args)  # Real B16 append/fsync settles before its budget is consumed.
            deadline = v.helper.lifecycle_operation.budget.deadline
            v.helper.clock = v.helper.lifecycle_operation.budget.clock = lambda: deadline + 1
        v.helper.audit.outcome = audit_late
    try:
        v.admit()
    finally:
        if lock:
            lock.close()
    terminal = 'cancelled' if method == 'CancelInvite' else 'recovered'
    expected = dict(outcome='complete', invite=terminal, cleanup='complete')
    if case == 'absent': expected = dict(outcome='complete', invite='none', cleanup='not_needed')
    if case == 'minter': expected = dict(outcome='partial_cleanup', invite='cancelled', cleanup='uncertain')
    if case in ('journal_busy', 'connector_uid'): expected = dict(outcome='refused', invite='unknown', cleanup='unknown')
    if case in ('ipc', 'lost_reply', 'late', 'audit_late', 'lock_exit'): expected = dict(outcome='uncertain', invite='uncertain', cleanup='uncertain')
    assert v.helper.lifecycle_result == expected
    assert v.helper.inflight is None and len(v.original.calls) == 1, 'no new mint'
    assert bool(v.events) == (case in ('complete', 'minter', 'late', 'audit_late', 'lock_exit'))
    if case in ('complete', 'late', 'audit_late', 'lock_exit'):
        assert v.record() == initial | {'outcome': 'recovered'}
    elif case != 'absent':
        assert v.record() == initial | {'outcome': 'issued' if case in ('journal_busy', 'connector_uid') else 'uncertain'}
    if case in ('complete', 'minter', 'lost_reply', 'late', 'audit_late', 'lock_exit'):
        assert v.trust.load().invite_record is None
    else:
        assert v.trust.load().invite_record is not None
    rows = list(map(json.loads, v.helper.audit.path.read_text().splitlines()))
    assert len(rows) == (3 if case == 'audit_late' else 2) and rows[0]['stage'] == 'intent'
    assert rows[0]['event'] == ('invite_cancelled' if method == 'CancelInvite' else 'invite_recovered')
    assert rows[-1]['outcome'] == ('uncertain' if case in ('ipc', 'lost_reply', 'late', 'audit_late', 'lock_exit') else
                                   'refused' if case in ('journal_busy', 'connector_uid') else 'succeeded')
    if case == 'audit_late':
        assert [row['stage'] for row in rows] == ['intent', 'outcome', 'uncertain']
        assert rows[1]['outcome'] == 'succeeded'  # Preserve the settled B16 record.
        v.helper.status_lock, v.helper.status_worker = threading.Lock(), None
        observed = SimpleNamespace(generation=7, operation='b' * 32, release_uid=1000, phase='ready')
        v.helper.generations = SimpleNamespace(current_generation=lambda _: observed)
        v.helper.control.status = lambda: SimpleNamespace(owned=True, release_uid=1000, ready=True)
        monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args=(), **kw: SimpleNamespace(start=lambda: target(*args)))
        monkeypatch.setattr(v.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
        v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
        reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
        v.message.new_method_reply = lambda: reply
        v.helper.connection.send_message = Mock()
        v.renew()  # Isolate projection with the captured observation on a fresh test helper.
        v.helper._status_v2(v.message, ':1.42')
        body = v.helper.connection.send_message.call_args.args[0].body.unpack()[0]
        status = json.loads(body)
        assert status['invite']['state'] == status['cleanup']['state'] == 'uncertain'
        assert status['invite']['age_seconds'] == status['cleanup']['age_seconds'] == 0
    call = v.helper.authority.call.call_args.args[1].unpack()
    assert call[0][1]['name'].unpack() == ':1.42'
    assert call[1] == 'ai.happyranch.remote-access.' + v.h.LIFECYCLE_ACTIONS[method]
    assert call[3] == 1 and call[4]
    assert method in v.h.METHODS


@pytest.mark.parametrize('method', ['CancelInvite', 'RecoverInvite'])
@pytest.mark.parametrize('change', ['uid', 'owner', 'denied', 'deadline', 'generation', 'busy', 'app_id', 'fd', 'sender', 'capture_uid'])
def test_invite_capture_refuses_before_effect(invite_mount: Any, monkeypatch: pytest.MonkeyPatch,
                                             method: str, change: str) -> None:
    v = invite_mount
    v.message.get_member = lambda: method
    initial = v.journal.read_bytes()
    if change in ('busy', 'app_id', 'fd', 'sender', 'capture_uid'):
        if change == 'busy': v.helper.inflight = object()
        if change == 'app_id': v.message.get_signature = lambda: 's'
        if change == 'fd': v.message.get_unix_fd_list = lambda: SimpleNamespace(get_length=lambda: 1)
        if change == 'sender': v.message.get_sender = lambda: 'app.selected.identity'
        if change == 'capture_uid':
            v.helper.connection.call_sync.side_effect = [Variant('', (1000,)), Variant('', (1001,))]
        with pytest.raises((v.h.Refused, v.h._helper_lifecycle.LifecycleRefused)):
            v.helper._start_lifecycle(v.message)
        assert not v.helper.authority.call.called
    else:
        v.helper._start_lifecycle(v.message)
        capture = v.helper.inflight
        if change == 'uid': v.helper.connection.call_sync.return_value = Variant('', (1001,))
        if change == 'owner': monkeypatch.setattr(v.h, 'bootstrap_owner', lambda _: object())
        if change == 'generation': v.token['operation'] = 'e' * 32
        if change == 'deadline': v.helper.clock = lambda: capture.deadline
        v.helper._authorized(v.helper.authority, Variant('', ((change != 'denied', False, {}),)), capture)
        assert v.helper._error.called and not v.helper._reply.called
        assert v.helper.inflight is None
    assert v.journal.read_bytes() == initial and v.trust.load().invite_record is not None
    assert not v.events and not v.reader.recover_invite.called and not v.helper.audit.path.exists()


@pytest.mark.parametrize('method', ['CancelInvite', 'RecoverInvite'])
@pytest.mark.parametrize('change', ['uid', 'owner', 'generation', 'deadline', 'disconnect'])
def test_invite_live_callback_refuses_changes(invite_mount: Any, monkeypatch: pytest.MonkeyPatch,
                                            method: str, change: str) -> None:
    v = invite_mount
    v.message.get_member = lambda: method
    original = type(v.issuer)._write
    def write(issuer: Any, parent: int, record: dict) -> None:
        original(issuer, parent, record)
        if change == 'uid': v.helper.connection.call_sync.return_value = Variant('', (1001,))
        if change == 'owner': monkeypatch.setattr(v.h, 'bootstrap_owner', lambda _: object())
        if change == 'generation': v.token['operation'] = 'e' * 32
        if change == 'deadline':
            v.helper.clock = v.helper.lifecycle_operation.budget.clock = lambda: v.helper.lifecycle_operation.budget.deadline
        if change == 'disconnect': v.helper.connection.call_sync.side_effect = OSError('caller gone')
    monkeypatch.setattr(type(v.issuer), '_write', write)
    v.admit()
    assert v.record()['outcome'] == 'uncertain'
    assert v.helper.lifecycle_result['outcome'] == 'uncertain'
    assert v.trust.load().invite_record is not None and not v.control.calls and not v.events
    assert v.helper.inflight is None


@pytest.mark.parametrize('method', ['CancelInvite', 'RecoverInvite'])
def test_invite_audit_failure_blocks_effects(invite_mount: Any, method: str) -> None:
    v = invite_mount
    v.message.get_member = lambda: method
    initial = v.journal.read_bytes()
    v.helper.audit.intent = Mock(side_effect=OSError('audit unavailable'))
    v.admit()
    assert v.helper.lifecycle_result['outcome'] == 'refused'
    assert v.journal.read_bytes() == initial and v.trust.load().invite_record is not None
    assert not v.reader.recover_invite.called and not v.events


@pytest.mark.parametrize('method', ['CancelInvite', 'RecoverInvite'])
def test_invite_status_staleness_and_binding(invite_mount: Any, monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    v = invite_mount
    v.message.get_member = lambda: method
    v.admit()
    v.renew()  # Projection fixture retains the observation; public exit is tested separately.
    v.helper.status_lock, v.helper.status_worker = threading.Lock(), None
    observed = SimpleNamespace(generation=7, operation='b' * 32, release_uid=1000, phase='ready')
    v.helper.generations = SimpleNamespace(current_generation=lambda _: observed)
    v.helper.control.status = lambda: SimpleNamespace(owned=True, release_uid=1000, ready=True)
    monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args=(), **kw: SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(v.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
    v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
    v.message.new_method_reply = lambda: reply
    v.helper.connection.send_message = Mock()
    at = v.helper.invite_observation[-1]
    for case in ('fresh', 'stale', 'operation', 'uid'):
        monkeypatch.setattr(v.h.time, 'monotonic', lambda: at + (31 if case == 'stale' else 1))
        observed.operation = 'e' * 32 if case == 'operation' else 'b' * 32
        observed.release_uid = 1001 if case == 'uid' else 1000
        v.helper._status_v2(v.message, ':1.42')
        if case == 'uid':
            v.helper._error.assert_called_with(v.message, 'changed')
            continue
        body = v.helper.connection.send_message.call_args.args[0].body.unpack()[0]
        result = json.loads(body)
        assert set(result) == {'version', 'setup', 'runtime', 'invite', 'address', 'policy', 'cleanup'}
        expected = ('cancelled' if method == 'CancelInvite' else 'recovered') if case == 'fresh' else (
            'stale' if case == 'stale' else 'unknown')
        assert result['invite']['state'] == expected
        assert result['cleanup']['state'] == ('complete' if case == 'fresh' else 'stale' if case == 'stale' else 'unknown')


@pytest.mark.parametrize('case', ['acknowledged', 'denied', 'late'])
def test_invite_pipe_live_callback(monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    from runtime.remote_access import helper_invite
    called = []
    source = Path(__file__).resolve().parents[1] / 'runtime/remote_access/helper_invite.py'
    script = ('import sys,json,runpy; h=runpy.run_path(sys.argv[1]); '
              'r=json.loads(sys.stdin.buffer.readline()); h["confirm"](r["deadline"]); '
              'print(\'{"outcome":"complete","invite":"none","cleanup":"not_needed"}\',flush=True)')
    deadline = time.monotonic() + 2
    def commit() -> None:
        called.append(True)
        if case == 'denied': raise ValueError('caller gone')
        if case == 'late': monkeypatch.setattr(helper_invite.time, 'monotonic', lambda: deadline)
    if case == 'acknowledged':
        result = helper_invite.effect((sys.executable, '-I', '-c', script, str(source)), {'deadline': deadline}, commit)
        assert result == dict(outcome='complete', invite='none', cleanup='not_needed')
    else:
        with pytest.raises((ValueError, TimeoutError)):
            helper_invite.effect((sys.executable, '-I', '-c', script, str(source)), {'deadline': deadline}, commit)
    assert called == [True]


@pytest.mark.parametrize('change', ['current', 'uid', 'config', 'ca', 'operation'])
def test_invite_protected_capture(store: Any, change: str) -> None:
    from runtime.remote_access.helper_invite_backend import HelperInviteBackend
    from scripts.test_home_activation import config_record, CONFIG
    from scripts.test_invite_v2 import SWIFT_CA
    ca = ssl.DER_cert_to_PEM_cert(SWIFT_CA).encode('ascii')
    config, receipt = config_record(), receipt_record('ready')
    config['ca_der_sha256'] = receipt['ca_der_sha256'] = hashlib.sha256(SWIFT_CA).hexdigest()
    receipt['member_digests']['/' + CONFIG] = hashlib.sha256(encoded(config)).hexdigest()
    receipt['member_digests']['/etc/happyranch/control-ca.pem'] = hashlib.sha256(ca).hexdigest()
    put(store._io.root, CONFIG, encoded(config))
    put(store._io.root, RECEIPT, encoded(receipt))
    path = put(store._io.root, 'etc/happyranch/control-ca.pem', ca)
    path.chmod(0o640)
    store._io._account = lambda **kw: (os.getuid(), os.getgid())
    store._io._headscale_members = lambda: {'/etc/happyranch/control-ca.pem': ((os.getuid(), os.getgid()), 0o640)}
    child = HelperInviteBackend(store._io)
    initial = child.capture(1000)
    assert json.loads(initial) == dict(uid=1000, generation=7, operation='b' * 32,
        configuration=receipt['member_digests']['/' + CONFIG], ca=receipt['ca_der_sha256'])
    assert backend.HelperLifecycleBackend(store._io).capture('CancelInvite', 1000) == initial
    assert backend.HelperLifecycleBackend(store._io).capture('RecoverInvite', 1000) == initial
    if change == 'uid':
        with pytest.raises(ValueError): child.capture(1001)
    elif change == 'config':
        config['dial_ip'] = '192.168.1.41'
        put(store._io.root, CONFIG, encoded(config))
        with pytest.raises(ValueError): child.capture(1000)
    elif change == 'ca':
        path.write_bytes(ca + b'\n')
        with pytest.raises(ValueError): child.capture(1000)
    elif change == 'operation':
        receipt['operation_id'] = 'e' * 32
        put(store._io.root, RECEIPT, encoded(receipt))
        assert child.capture(1000) != initial
    else:
        assert child.capture(1000) == initial


@pytest.fixture
def issue_mount(mount: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Real issuer/minter/journal/serving pairing; only native/admin transport is isolated."""
    from datetime import datetime, timezone
    from runtime.remote_access import helper_invite_backend as b
    from runtime.remote_access.invite_control import InviteControl
    from scripts.test_invite_issuer import setup as issuer_setup
    from scripts.test_home_minter import setup as minter_setup
    v = mount
    # Observe the real serialized delivery at the Gio seam, after construction.
    del v.helper._reply
    v.sent = Mock()
    v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)

    class Reply:
        def set_body(self, variant: Variant) -> None:
            self.frame = json.loads(variant.unpack()[0])

    v.message.new_method_reply = Reply
    v.helper.connection.send_message = lambda reply, flags: v.sent(v.message, reply.frame)
    issuer, _, manager, trust, clock = issuer_setup(tmp_path)
    locked, admin, records, admin_clock, events = minter_setup()
    clock.now = admin_clock.now = datetime.now(timezone.utc)
    destination = tmp_path / b.HOME_ISSUER
    destination.parent.mkdir(parents=True)
    for parent in (tmp_path / 'var', tmp_path / 'var/lib', destination.parent):
        parent.chmod(0o700 if parent == destination.parent else 0o755)
    issuer._state_dir.rename(destination)
    issuer._state_dir = destination
    held = []
    @contextmanager
    def lock() -> Any:
        held.append(True)
        try:
            yield locked
        finally:
            held.pop()
    monkeypatch.setattr(b.home_admin, '_locked', lock)
    token = dict(uid=1000, generation=7, operation='b' * 32, configuration='c' * 64, ca='d' * 64)
    (tmp_path / 'etc/happyranch').mkdir(parents=True, exist_ok=True)
    for parent in (tmp_path / 'etc', tmp_path / 'etc/happyranch'):
        parent.chmod(0o755)
    child = b.HelperInviteBackend(backend.ManagedInstaller(root=tmp_path, root_owner=(os.getuid(), os.getgid())))
    monkeypatch.setattr(child, '_config', lambda uid: (token, issuer._config))
    control = SimpleNamespace(status=Mock(side_effect=lambda: SimpleNamespace(
        owned=True, release_uid=1000, generation=trust.snapshot()[1])))
    serving = InviteControl(manager)
    def reserve(generation: int, digest: str, expires: int, deadline: float, commit: Any) -> int:
        assert held and v.helper.inflight and not v.sent.called
        assert len(digest) == 64 and deadline == v.helper.lifecycle_operation.budget.deadline
        assert json.loads(v.helper.audit.path.read_text().splitlines()[-1])['stage'] == 'intent'
        commit()
        return serving.reserve_invite(generation, digest, expires, deadline=deadline)
    control.reserve_invite = Mock(side_effect=reserve)
    monkeypatch.setattr(b, 'ControlClient', lambda: control)
    v.helper.clock = time.monotonic
    v.message.get_member = lambda: 'IssueInvite'
    v.reader.current_generation.side_effect = lambda _: child.capture(1000)
    def issue(expected: str, deadline: float, commit: Any) -> dict:
        assert not v.sent.called, 'IssueInvite must not send accepted'
        assert deadline == v.helper.lifecycle_operation.budget.deadline
        assert 0 < deadline - time.monotonic() <= 120
        return child.dispatch('IssueInvite', 1000, 'issue', expected,
                              deadline=deadline, before_commit=commit)
    v.reader.issue_invite = Mock(side_effect=issue)
    v.issuer, v.manager, v.trust, v.control = issuer, manager, trust, control
    v.admin, v.events, v.records, v.child, v.token = admin, events, records, child, token
    v.journal = destination / 'invite-issuer.json'
    v.record = lambda: json.loads(v.journal.read_bytes())
    return v


def test_issue_invite_single_reply_and_secrecy(issue_mount: Any, monkeypatch: pytest.MonkeyPatch,
                                              caplog: Any, capsys: Any) -> None:
    from runtime.remote_access.invite_v2 import decode
    v = issue_mount
    original = v.sent
    def reply(message: Any, frame: dict) -> None:
        assert v.helper.inflight and v.record()['outcome'] == 'issued'
        rows = list(map(json.loads, v.helper.audit.path.read_text().splitlines()))
        assert [row['stage'] for row in rows] == ['intent', 'outcome']
        assert rows[-1]['outcome'] == 'succeeded'
    original.side_effect = reply
    v.admit()
    original.assert_called_once()
    frame = original.call_args.args[1]
    assert set(frame) == {'result', 'invite', 'expires_at'} and frame['result'] == 'complete'
    decoded = decode(frame['invite'], now=int(time.time()))
    assert decoded.expires_at == frame['expires_at']
    assert v.helper.inflight is None and len(v.admin.keys) == 1
    assert v.control.reserve_invite.call_count == 2
    assert v.trust.load().invite_record.secret_digest == hashlib.sha256(decoded.pair_secret.encode()).hexdigest()
    observed = SimpleNamespace(generation=7, operation='b' * 32, release_uid=1000)
    invite, _ = v.helper._invite_status(1000, observed, time.monotonic() + 2)
    assert invite.state.value == 'issued' and invite.deadline_utc_seconds == frame['expires_at']
    v.helper.status_lock, v.helper.status_worker = threading.Lock(), None
    observed.phase = 'ready'
    v.helper.generations = SimpleNamespace(current_generation=lambda _: observed)
    v.helper.control.status = lambda: SimpleNamespace(owned=True, release_uid=1000, ready=True)
    monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args=(), **kw: SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(v.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
    v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    status_reply = SimpleNamespace(set_body=lambda body: setattr(status_reply, 'body', body))
    v.message.new_method_reply = lambda: status_reply
    v.helper.connection.send_message = Mock()
    v.renew()  # Projection fixture retains the observation on a fresh test helper.
    v.helper._status_v2(v.message, ':1.42')
    status_text = v.helper.connection.send_message.call_args.args[0].body.unpack()[0]
    assert frame['invite'] not in status_text
    status = json.loads(status_text)
    assert status['invite']['state'] == 'issued' and status['invite']['deadline_utc_seconds'] == frame['expires_at']
    assert frame['invite'] not in repr(v.helper.lifecycle_result) + repr(v.helper.invite_observation)
    assert frame['invite'] not in v.journal.read_text() + v.helper.audit.path.read_text() + caplog.text
    assert frame['invite'] not in ''.join(capsys.readouterr())
    assert 'IssueInvite' in v.h.METHODS
    call = v.helper.authority.call.call_args.args[1].unpack()
    assert call[0][1]['name'].unpack() == ':1.42'
    assert call[1] == 'ai.happyranch.remote-access.issue-invite' and call[3] == 1


@pytest.mark.parametrize('change', ['uid', 'owner', 'denied', 'deadline', 'generation', 'busy', 'input', 'fd', 'sender', 'capture_uid'])
def test_issue_invite_admission_refuses_before_effect(issue_mount: Any, monkeypatch: pytest.MonkeyPatch,
                                                     change: str) -> None:
    v = issue_mount
    if change in ('busy', 'input', 'fd', 'sender', 'capture_uid'):
        if change == 'busy': v.helper.inflight = object()
        if change == 'input': v.message.get_signature = lambda: 's'
        if change == 'fd': v.message.get_unix_fd_list = lambda: SimpleNamespace(get_length=lambda: 1)
        if change == 'sender': v.message.get_sender = lambda: 'caller-selected'
        if change == 'capture_uid':
            v.helper.connection.call_sync.side_effect = [Variant('', (1000,)), Variant('', (1001,))]
        with pytest.raises((v.h.Refused, v.h._helper_lifecycle.LifecycleRefused)):
            v.helper._start_lifecycle(v.message)
        assert not v.helper.authority.call.called
    else:
        v.helper._start_lifecycle(v.message)
        capture = v.helper.inflight
        if change == 'uid': v.helper.connection.call_sync.return_value = Variant('', (1001,))
        if change == 'owner': monkeypatch.setattr(v.h, 'bootstrap_owner', lambda _: object())
        if change == 'generation': v.token['operation'] = 'e' * 32
        if change == 'deadline': v.helper.clock = lambda: capture.deadline
        v.helper._authorized(v.helper.authority, Variant('', ((change != 'denied', False, {}),)), capture)
        assert v.helper._error.called and not v.sent.called and v.helper.inflight is None
    assert not v.journal.exists() and not v.events and not v.reader.issue_invite.called
    assert not v.helper.audit.path.exists()


@pytest.mark.parametrize('case', ['unavailable', 'connector_uid', 'lost_reserve', 'minter_refused', 'minter_uncertain',
                                  'late', 'audit_late', 'expiry_final_read', 'deadline_final_read',
                                  'audit_intent', 'generation_drift', 'disconnect', 'reply_loss'])
def test_issue_invite_refusal_uncertainty_and_deadline(issue_mount: Any, case: str,
                                                     monkeypatch: pytest.MonkeyPatch,
                                                     caplog: Any, capsys: Any) -> None:
    from runtime.remote_access.home_minter import AdminRefused
    v = issue_mount
    if case == 'unavailable': v.control.status.side_effect = OSError('synthetic connector down')
    if case == 'connector_uid':
        v.control.status.side_effect = lambda: SimpleNamespace(owned=True, release_uid=1001, generation=0)
    if case in ('minter_refused', 'minter_uncertain'):
        v.admin.create_error = AdminRefused() if case == 'minter_refused' else TimeoutError('synthetic key loss')
    if case == 'lost_reserve':
        original = v.control.reserve_invite.side_effect
        def reserve(*args: Any) -> int:
            result = original(*args)
            if v.control.reserve_invite.call_count == 2:
                raise OSError('synthetic lost reserve reply')
            return result
        v.control.reserve_invite.side_effect = reserve
    if case in ('generation_drift', 'disconnect'):
        original = v.control.reserve_invite.side_effect
        def drift(*args: Any) -> int:
            if case == 'generation_drift': v.token['operation'] = 'e' * 32
            else: v.helper._cancel('disconnected')
            return original(*args)
        v.control.reserve_invite.side_effect = drift
    if case == 'late':
        original = v.reader.issue_invite.side_effect
        def late(*args: Any) -> dict:
            frame = original(*args)
            v.helper.clock = v.helper.lifecycle_operation.budget.clock = lambda: args[1]
            return frame
        v.reader.issue_invite.side_effect = late
    if case == 'audit_late':
        original = v.helper.audit.outcome
        def audit_late(*args: Any) -> None:
            original(*args)
            deadline = v.helper.lifecycle_operation.budget.deadline
            v.helper.clock = v.helper.lifecycle_operation.budget.clock = lambda: deadline + 1
        v.helper.audit.outcome = audit_late
    final_read = case in ('expiry_final_read', 'deadline_final_read')
    settled = {}
    if final_read:
        from datetime import datetime, timedelta, timezone
        if case == 'expiry_final_read':
            v.admin.created['expiration'] = datetime.now(timezone.utc) + timedelta(seconds=2.5)
        original = v.reader.issue_invite.side_effect
        def issue_then_slow_read(*args: Any) -> dict:
            frame = original(*args)
            settled.update(frame=frame, journal=v.journal.read_bytes(), reads=0)
            generation = v.reader.current_generation.side_effect
            def slow_generation(*values: Any) -> str:
                settled['reads'] += 1
                if settled['reads'] == 2:
                    assert v.helper.inflight is not None
                    rows = list(map(json.loads, v.helper.audit.path.read_text().splitlines()))
                    assert [row['stage'] for row in rows] == ['intent', 'outcome']
                    assert rows[1]['outcome'] == 'succeeded'
                    if case == 'expiry_final_read':
                        time.sleep(max(0.0, frame['expires_at'] + .03 - time.time()))
                        assert frame['expires_at'] <= time.time()
                        assert v.helper.lifecycle_operation.budget.remaining() > 0
                    else:
                        deadline = v.helper.lifecycle_operation.budget.deadline
                        v.helper.lifecycle_operation.budget.clock = lambda: deadline
                    settled['final_read_completed'] = True
                return generation(*values)
            v.reader.current_generation.side_effect = slow_generation
            return frame
        v.reader.issue_invite.side_effect = issue_then_slow_read
        def uncertain_reply(message: Any, category: str) -> None:
            assert message is v.message and category == 'uncertain' and v.helper.inflight is not None
            assert v.journal.read_bytes() == settled['journal']
            rows = list(map(json.loads, v.helper.audit.path.read_text().splitlines()))
            assert [row['stage'] for row in rows] == ['intent', 'outcome', 'uncertain']
        v.helper._error.side_effect = uncertain_reply
    if case == 'audit_intent': v.helper.audit.intent = Mock(side_effect=OSError('synthetic audit down'))
    if case == 'reply_loss': v.sent.side_effect = OSError('synthetic lost method reply')
    v.admit()
    refused = case in ('unavailable', 'connector_uid', 'minter_refused', 'audit_intent')
    assert v.helper.lifecycle_result['outcome'] == ('refused' if refused else 'uncertain')
    if case == 'reply_loss':
        assert v.sent.call_count == 1 and not v.helper._error.called
    else:
        assert not v.sent.called and v.helper._error.call_count == 1
        assert v.helper._error.call_args.args[1] == ('unavailable' if refused else 'uncertain')
    assert v.helper.inflight is None
    creates = [event for event in v.events if event[0] == 'create']
    assert bool(creates) == (final_read or case in ('lost_reserve', 'minter_refused', 'minter_uncertain', 'late', 'audit_late', 'reply_loss'))
    if case in ('unavailable', 'connector_uid', 'audit_intent'): assert not v.journal.exists()
    if case in ('lost_reserve', 'minter_uncertain', 'generation_drift', 'disconnect'):
        assert v.record()['outcome'] == 'uncertain'
    if final_read or case in ('late', 'audit_late', 'reply_loss'):
        assert v.record()['outcome'] == 'issued'  # Consumed; NEVER fetch/re-deliver.
        assert v.helper.lifecycle_result['invite'] == 'uncertain'
    if final_read or case == 'audit_late':
        rows = list(map(json.loads, v.helper.audit.path.read_text().splitlines()))
        assert [row['stage'] for row in rows] == ['intent', 'outcome', 'uncertain']
        assert rows[1]['outcome'] == 'succeeded'
    if final_read:
        assert settled['reads'] == 2 and settled['final_read_completed']
        assert v.journal.read_bytes() == settled['journal']
        if case == 'expiry_final_read':
            assert settled['frame']['expires_at'] <= time.time()
            assert v.helper.lifecycle_operation.budget.remaining() > 0
        assert len(v.admin.keys) == 1 and v.control.reserve_invite.call_count == 2
        observed = SimpleNamespace(generation=7, operation='b' * 32, release_uid=1000, phase='ready')
        v.helper.status_lock, v.helper.status_worker = threading.Lock(), None
        v.helper.generations = SimpleNamespace(current_generation=lambda _: observed)
        v.helper.control.status = lambda: SimpleNamespace(owned=True, release_uid=1000, ready=True)
        monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args=(), **kw: SimpleNamespace(start=lambda: target(*args)))
        monkeypatch.setattr(v.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
        v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
        status_reply = SimpleNamespace(set_body=lambda body: setattr(status_reply, 'body', body))
        v.message.new_method_reply = lambda: status_reply
        v.helper.connection.send_message = Mock()
        v.renew()  # Isolate the StatusV2 projection from public admission retirement.
        v.helper._status_v2(v.message, ':1.42')
        v.helper.connection.send_message.assert_called_once()
        status_text = status_reply.body.unpack()[0]
        status = json.loads(status_text)
        assert status['invite']['state'] == 'uncertain' and status['invite']['deadline_utc_seconds'] is None
        assert status['cleanup']['state'] == 'uncertain'
        retained = (status_text + repr(v.helper.lifecycle_result) + repr(v.helper.invite_observation)
                    + v.journal.read_text() + v.helper.audit.path.read_text()
                    + repr(v.helper._error.call_args) + caplog.text + ''.join(capsys.readouterr()))
        assert settled['frame']['invite'] not in retained


def test_issue_invite_rate_limit_no_second_delivery(issue_mount: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = issue_mount
    v.admit()
    assert v.sent.call_count == 1
    observed_at = v.helper.invite_observation[-1]
    initial = v.journal.read_bytes()
    v.sent.reset_mock()
    v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    v.message.new_method_error_literal = lambda name, category: SimpleNamespace(name=name, category=category)
    v.helper.connection.send_message = Mock()
    v.helper._error = Mock(wraps=v.h.RemoteAccessHelper._error.__get__(v.helper))
    v.renew()
    v.admit()
    assert v.helper.lifecycle_result['outcome'] == 'refused' and not v.sent.called
    v.helper._error.assert_called_once_with(v.message, 'host-state-unrecognized-invite_rate_limited')
    v.helper.connection.send_message.assert_called_once()
    refusal = v.helper.connection.send_message.call_args.args[0]
    assert refusal.name == v.h.INTERFACE + '.Error.host_state_unrecognized_invite_rate_limited'
    assert len(v.admin.keys) == 1 and v.control.reserve_invite.call_count == 2
    assert v.journal.read_bytes() == initial and v.helper.inflight is None
    v.renew()  # The lifecycle owner exits; retain its observation for projection.
    observed = SimpleNamespace(generation=7, operation='b' * 32, release_uid=1000, phase='ready')
    v.helper.generations = SimpleNamespace(current_generation=lambda _: observed)
    v.helper.control.status = lambda: SimpleNamespace(owned=True, release_uid=1000, ready=True)
    monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args=(), **kw:
                        SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(v.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
    v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
    v.message.new_method_reply = lambda: reply
    v.helper.connection.send_message = Mock()
    monkeypatch.setattr(v.h.time, 'monotonic', lambda: observed_at + 1)
    v.helper._status_v2(v.message, ':1.42')
    status = json.loads(v.helper.connection.send_message.call_args.args[0].body.unpack()[0])
    assert status['invite'] == dict(state='issued', age_seconds=1,
                                    deadline_utc_seconds=v.record()['expires_at'])
    assert v.journal.read_bytes() == initial and len(v.admin.keys) == 1


@pytest.mark.parametrize('case', ['valid_large', 'repeat_ready', 'oversize', 'frame_at_limit', 'frame_limit', 'malformed', 'duplicate', 'extra', 'prefix', 'alphabet',
                                  'too_long', 'bool_expiry', 'expired', 'future_expiry'])
def test_issue_invite_real_child_frame_is_bounded_and_validated(issue_mount: Any, monkeypatch: pytest.MonkeyPatch,
                                                               case: str) -> None:
    from runtime.remote_access import helper_generation as generation
    v = issue_mount
    frame = dict(result='complete', invite='hrinvite2:' + 'A' * 5490, expires_at=int(time.time()) + 240)
    if case == 'extra': frame['unexpected'] = True
    if case == 'prefix': frame['invite'] = 'hrinvite2:hrinvite2:AA'
    if case == 'alphabet': frame['invite'] = 'hrinvite2:AA='
    if case == 'too_long': frame['invite'] += 'A'
    if case == 'bool_expiry': frame['expires_at'] = True
    # Keep invalid expiry fixtures well clear of child/validation clock boundaries.
    if case == 'expired': frame['expires_at'] = int(time.time()) - 3600
    if case == 'future_expiry': frame['expires_at'] = int(time.time()) + 3600
    raw = json.dumps(frame, separators=(',', ':')) + '\n'
    if case in ('frame_at_limit', 'frame_limit'):
        limit = 6144 if case == 'frame_at_limit' else 6145
        raw = raw[:-1] + ' ' * (limit - len(raw)) + '\n'
    if case == 'duplicate': raw = raw.replace('"result":', '"result":"complete","result":')
    if case == 'malformed': raw = '{synthetic malformed}\n'
    if case == 'oversize': raw = json.dumps({'result': 'complete', 'invite': 'A' * 6200}) + '\n'
    source = Path(__file__).resolve().parents[1] / 'runtime/remote_access/helper_invite.py'
    confirmations = 270 if case == 'repeat_ready' else 1
    script = ('import sys,json,runpy; h=runpy.run_path(sys.argv[1]); '
              'r=json.loads(sys.stdin.buffer.readline()); '
              f'[h["confirm"](r["deadline"]) for _ in range({confirmations})]; '
              'sys.stdout.write(sys.argv[2]); sys.stdout.flush()')
    monkeypatch.setattr(generation, 'LIFECYCLE_COMMAND', (sys.executable, '-I', '-c', script, str(source), raw))
    client = generation.HomeLifecycleClient('IssueInvite', 1000)
    client.activation = v.helper._activation()
    v.reader.issue_invite.side_effect = client.issue_invite
    v.admit()
    if case in ('valid_large', 'repeat_ready', 'frame_at_limit'):
        v.sent.assert_called_once_with(v.message, frame)
    else:
        assert not v.sent.called
        v.helper._error.assert_called_once_with(v.message, 'uncertain')
        assert v.helper.lifecycle_result['outcome'] == 'uncertain'
    assert v.helper.inflight is None


@pytest.mark.parametrize('method', ['CancelInvite', 'RecoverInvite'])
def test_invite_default_frame_cap_unchanged(method: str) -> None:
    from runtime.remote_access import helper_invite
    raw = json.dumps({'result': 'A' * 4200}) + '\n'
    script = 'import sys,json; json.loads(sys.stdin.buffer.readline()); sys.stdout.write(sys.argv[1]); sys.stdout.flush()'
    with pytest.raises(ValueError, match='unavailable'):
        helper_invite.effect((sys.executable, '-I', '-c', script, raw),
                            dict(method=method, deadline=time.monotonic() + 2), lambda: None)
    for size, accepted in ((4097, True), (4098, False)):
        data = b'{"x":"' + b'A' * (size - 9) + b'"}\n'
        assert len(data) == size
        for options in ({}, {'limit': 4096}):
            read, write = os.pipe()
            try:
                os.write(write, data)
                os.close(write)
                if accepted:
                    assert helper_invite.read_frame(read, time.monotonic() + 2, **options) == {'x': 'A' * (size - 9)}
                else:
                    with pytest.raises(ValueError, match='unavailable'):
                        helper_invite.read_frame(read, time.monotonic() + 2, **options)
            finally:
                os.close(read)


@pytest.mark.parametrize('method', ['Enable', 'ReplaceFailed', 'Disable', 'CancelInvite', 'RecoverInvite'])
def test_other_lifecycle_methods_keep_accepted_first(mount: Any, method: str) -> None:
    v = mount
    v.message.get_member = lambda: method
    seen = []
    def run(operation: Any) -> None:
        v.helper._reply.assert_called_once_with(v.message, 'accepted')
        assert v.helper.inflight is operation.capture
        seen.append(method)
        v.helper.release(operation.capture)
    v.helper._run_lifecycle = run
    v.admit()
    assert seen == [method] and v.helper.inflight is None


def test_issue_error_uses_closed_category_without_secret(issue_mount: Any, caplog: Any) -> None:
    v = issue_mount
    v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    v.message.new_method_error_literal = Mock(return_value=object())
    v.helper.connection.send_message = Mock()
    v.h.RemoteAccessHelper._error(v.helper, v.message, 'uncertain')
    v.message.new_method_error_literal.assert_called_once_with(v.h.INTERFACE + '.Error.uncertain', 'uncertain')
    v.h.RemoteAccessHelper._error(v.helper, v.message, 'hrinvite2:SYNTHETIC_PRIVATE_VALUE')
    v.message.new_method_error_literal.assert_called_with(v.h.INTERFACE + '.Error.unavailable', 'unavailable')
    assert 'hrinvite2:' not in caplog.text


@pytest.mark.parametrize('method', ['Status', 'StatusV2'])
@pytest.mark.parametrize('serving', [False, True])
@pytest.mark.parametrize('case,setup', [('ready', 'ready'), ('inactive', 'runtime_unavailable'),
    ('activating', 'setup_unverified'), ('deactivating', 'setup_unverified'),
    ('partial', 'partial_cleanup'), ('failed', 'failed_uncertain'), ('prepared', 'prepared_no_receipt'),
    ('renewal', 'renewal_failed'), ('prepared-receipt', 'setup_unverified')])
def test_thr327_live_setup_status(composition: Any, mount: Any, monkeypatch: pytest.MonkeyPatch,
                                 method: str, case: str, setup: str, serving: bool) -> None:
    from dataclasses import replace
    v, m, uid = composition, mount, os.getuid()
    if case == 'prepared':
        with v.transactions.locked() as directory:
            v.lifecycle._enable_staging(uid, 'clean', directory, time.monotonic() + 480)
        assert v.receipts.current() is None
    else:
        v.lifecycle.dispatch('Enable', uid, 'enable', v.lifecycle.capture('Enable', uid),
                             deadline=time.monotonic() + 480)
        v.observers.close()
        if case in ('inactive', 'activating', 'deactivating'):
            v.states['happyranch-connector.service'] = case
        elif case == 'renewal':
            v.states['happyranch-remote-access-policy-renew.timer'] = 'inactive'
        elif case == 'failed':
            v.path('/var/lib/happyranch-remote-access/home-activation.json').write_bytes(
                replace(v.receipts.current(), phase='failed_uncertain').to_bytes())
        elif case == 'prepared-receipt':
            v.path('/var/lib/happyranch-remote-access/home-activation.json').write_bytes(
                replace(v.receipts.current(), phase='prepared',
                        local_node_stable_id=None, home_endpoint=None).to_bytes())
        elif case == 'partial':
            expected = v.lifecycle.capture('Disable', uid)
            assert v.lifecycle.dispatch('Disable', uid, 'stop', expected)['outcome'] == 'in_progress'
            with pytest.raises(backend.HeadscaleServiceError):
                v.lifecycle.dispatch('Disable', uid, 'cleanup', expected, revoke_succeeded=False)
    before, calls, mints = staged_inventory(v.fixture), list(v.calls), list(v.mints)
    def setup_status(remaining: float) -> dict:
        assert not m.helper.lock._is_owned(), 'Status reads must not hold the lifecycle mutation lock'
        return v.lifecycle.dispatch('Enable', uid, 'status', None)
    m.reader.address_status = lambda remaining: v.lifecycle.dispatch('Enable', uid, 'address', None)['address']
    m.reader.setup_status = setup_status
    m.reader.current_generation.side_effect = lambda _: v.lifecycle.capture('Enable', uid)
    m.helper.generations = SimpleNamespace(current_generation=lambda _: None)
    m.helper.connection.call_sync.return_value = Variant('', (uid,))
    # A stale connector's ready bit must not override the live owned unit state.
    m.helper.control.status = lambda: m.h.Snapshot(9, uid, True, 'ready', True, None, ())
    if not serving:
        m.helper.control.status = Mock(side_effect=m.h.Refused('unavailable'))
        if setup == 'ready':
            setup = 'runtime_unavailable'
    m.helper.cursors = {}
    m.message.get_member = lambda: method
    monkeypatch.setattr(m.h.threading, 'Thread', lambda target, args=(), **kw:
                        SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(m.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
    m.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
    m.message.new_method_reply = lambda: reply
    m.helper.connection.send_message = Mock()
    m.helper._reply = m.h.RemoteAccessHelper._reply.__get__(m.helper)
    m.helper._dispatch(m.message)
    m.helper.connection.send_message.assert_called_once()
    result = json.loads(reply.body.unpack()[0])
    if method == 'Status':
        legacy = {'prepared_no_receipt': 'pending', 'renewal_failed': 'paused', 'ready': 'ready'}.get(setup, 'failed')
        assert result['phase'] == legacy and result['ready'] is (setup == 'ready')
    else:
        assert result['setup']['state'] == setup
        assert result['address']['state'] == v.lifecycle.address_status(uid)['address']
        assert result['runtime']['state'] == ('available' if setup == 'ready' else 'unavailable')
    assert staged_inventory(v.fixture) == before and v.calls == calls and v.mints == mints
    assert not m.helper.authority.call.called and not m.reader.effect.called


@pytest.mark.parametrize('method', ['Status', 'StatusV2'])
@pytest.mark.parametrize('case', ['clean', 'staged-inert', 'partial', 'pending', 'unsafe', 'unknown', 'failed', 'source', 'txn',
    'founder-expired', 'replacement-expired', 'post-disable-expired'])
def test_thr327_closed_host_status(
        composition: Any, mount: Any, monkeypatch: pytest.MonkeyPatch, method: str, case: str) -> None:
    """Real retained-stage verification after closure; only child/Gio transport is isolated."""
    v, m = composition, mount
    aged = case in ('founder-expired', 'replacement-expired', 'post-disable-expired')
    if case in ('staged-inert', 'founder-expired', 'replacement-expired'):
        v.io.provision(release_user=v.fixture.user, data_home=v.fixture.home)
    elif case == 'post-disable-expired':
        from contextlib import ExitStack
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', v.lifecycle.capture('Enable', os.getuid()),
            deadline=time.monotonic() + 480)['outcome'] == 'ready'
        v.observers.close()
        v.observers = ExitStack()
        expected = v.lifecycle.capture('Disable', os.getuid())
        assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
        assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected, revoke_succeeded=True)['outcome'] == 'off'
        v.admin.users, v.admin.nodes = (), ()
    elif case != 'clean':
        corrupt_composition(v, case)
    if case == 'replacement-expired':
        from runtime.remote_access.home_activation import HomeActivationError
        v.io.publish_home_units()
        v.path('/etc/happyranch/provision.json').unlink()  # Unrecorded failed manual install.
        v.states['happyranch-connector.service'] = 'failed'
        release = v.path('/etc/happyranch/release-daemon.json').read_bytes()
        for _ in range(8):
            expected = v.lifecycle.capture('ReplaceFailed', os.getuid())
            try:
                result = v.lifecycle.dispatch('ReplaceFailed', os.getuid(), 'replace', expected)
            except HomeActivationError:
                assert v.io.replacement_inventory().journal_generation
            else:
                assert result == {'outcome': 'off', 'residue': []}
                break
        else:
            pytest.fail('v2 replacement did not close')
        assert v.path('/etc/happyranch/release-daemon.json').read_bytes() == release
        assert json.loads(v.path('/etc/happyranch/provision.json').read_bytes())['version'] == 1
    if aged:
        from scripts.test_installer_token_custody import expire_staged_policy
        from runtime.remote_access.policy import PolicyEnvelope, RoutePolicyConsumer, PolicyError
        delayed = expire_staged_policy(v.fixture, monkeypatch)
        policy_before = v.path('/etc/happyranch/policy.json').read_bytes()
        with pytest.raises(PolicyError):
            RoutePolicyConsumer.from_envelope(PolicyEnvelope.model_validate_json(policy_before)).require_current(delayed)
        runtime = v.path('/run/happyranch-tsnet-sidecar')
        runtime.mkdir(mode=0o755, exist_ok=True)
        (runtime / 'health.json').write_bytes(b'{"backend":"Running","ready":true,"stale":true}')
        (runtime / 'health.json').chmod(0o644)
        v.path('/run/happyranch-release-verifier').mkdir(mode=0o755, exist_ok=True)
        v.path('/var/lib/happyranch-remote-access').mkdir(mode=0o700, exist_ok=True)
        if case == 'founder-expired':
            # Exact reported founder host shape, including retained service identity.
            for directory in ('happyranch-connector', 'happyranch-tsnet-sidecar'):
                path = v.path('/var/lib/' + directory)
                path.mkdir(mode=0o700, exist_ok=True)
                assert list(path.iterdir()) == []
            assert list(v.path('/run/happyranch-release-verifier').iterdir()) == []
            assert v.io._account(create=False) is not None
    if case == 'staged-inert' or aged:
        assert v.io.inventory().detail == ('post-disable' if case == 'post-disable-expired' else 'staged-inert')
        assert v.path('/etc/happyranch/release-daemon.json').is_file()
        assert not v.path('/etc/happyranch/install-transaction.json').exists()
        assert v.receipts.current() is None and v.transactions.read_optional() is None
    uid = os.getuid()
    m.helper.connection.call_sync.return_value = Variant('', (uid,))
    m.helper.control = m.h.ControlClient(str(v.root / 'absent-connector.sock'))
    m.helper.cursors = {}
    m.helper.generations = SimpleNamespace(current_generation=lambda _: None)
    m.reader.current_generation.side_effect = lambda _: v.lifecycle.capture('Enable', uid)
    m.reader.setup_status.side_effect = lambda _: v.lifecycle.setup_status(uid)
    m.message.get_member = lambda: method
    monkeypatch.setattr(m.h.threading, 'Thread', lambda target, args=(), **kw:
                        SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(m.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
    m.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
    m.message.new_method_reply = lambda: reply
    m.message.new_method_error_literal = Mock(side_effect=lambda name, code: SimpleNamespace(name=name, code=code))
    m.helper.connection.send_message = Mock()
    m.helper._reply = m.h.RemoteAccessHelper._reply.__get__(m.helper)
    m.helper._error = m.h.RemoteAccessHelper._error.__get__(m.helper)
    before, calls = staged_inventory(v.fixture), list(v.calls)
    accounts, mints = list(v.account_creations), list(v.mints)
    m.helper._dispatch(m.message)
    m.helper.connection.send_message.assert_called_once()
    if case in ('clean', 'staged-inert') or aged:
        m.message.new_method_error_literal.assert_not_called()
        status = json.loads(reply.body.unpack()[0])
        if method == 'Status':
            assert status == dict(phase='off', ready=False, devices=[], pending=None, selected=None)
        else:
            assert status['setup'] == dict(state='off', age_seconds=0)
            assert status['runtime'] == dict(state='unavailable', age_seconds=0)
    else:
        m.message.new_method_error_literal.assert_called_once_with(
            m.h.INTERFACE + '.Error.host_state_unrecognized_unverified', 'host-state-unrecognized-unverified')
    assert staged_inventory(v.fixture) == before and v.calls == calls
    assert not m.helper.authority.call.called and not m.reader.effect.called
    assert not m.helper.audit.path.exists() and v.mints == mints and v.account_creations == accounts
    if aged:
        from runtime.remote_access.policy_renew_units import TIMER_NAME
        from scripts.test_home_activation_backend import assert_locked
        from runtime.remote_access import home_activation_owner
        reload = v.io.manager.daemon_reload
        checkpoints = []
        def strict_reload() -> None:
            txn = v.transactions.read_optional()
            if txn is not None and txn.effects[-1].name == 'headscale_start_verify':
                assert txn.effects[-1].state == 'intent'
                assert_locked(v)
                renewed = v.path('/etc/happyranch/policy.json').read_bytes()
                assert renewed != policy_before
                RoutePolicyConsumer.from_envelope(PolicyEnvelope.model_validate_json(renewed)).require_current(delayed)
                checkpoints.append('current before effect reload')
            reload()
        monkeypatch.setattr(v.io.manager, 'daemon_reload', strict_reload)
        # Readiness still requires a live peer. A health file is no observation.
        expected = v.lifecycle.capture('Enable', uid)
        assert json.loads(expected)['prestate'] == ('post-disable' if case == 'post-disable-expired' else 'staged-inert')
        assert v.lifecycle.dispatch('Enable', uid, 'enable', expected, deadline=time.monotonic() + 480)['outcome'] == 'ready'
        assert checkpoints == ['current before effect reload']
        assert v.receipts.current().phase == 'ready'
        assert v.calls.index(['enable', TIMER_NAME]) < v.calls.index(['start', home_activation_owner._TARGET])


def test_thr327_worker_waits_for_transient_main_lock(mount: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = mount
    queued = []
    monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args, **kw:
                        SimpleNamespace(start=lambda: queued.append((target, args))))
    v.admit()
    entered = threading.Event()
    def work() -> None:
        entered.set()
        queued[0][0](*queued[0][1])
    with v.helper.lock:
        worker = REAL_THREAD(target=work)
        worker.start()
        assert entered.wait(2)
        worker.join(.05)
        assert not v.effects
    worker.join(3)
    assert not worker.is_alive()
    assert v.effects == ['revoke', 'stop', 'cleanup']
    assert v.helper.lifecycle_result == {'outcome': 'off', 'residue': []}
    assert v.helper.inflight is None


def test_thr327_skipped_revoke_is_partial(mount: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = mount
    queued = []
    monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args, **kw:
                        SimpleNamespace(start=lambda: queued.append((target, args))))
    v.admit()
    operation = v.helper.lifecycle_operation
    original = operation.run_step
    skipped = []
    def step(execute: Any) -> Any:
        if not skipped:
            skipped.append(True)
            return operation.outcome
        return original(execute)
    operation.run_step = step
    queued[0][0](*queued[0][1])
    assert v.effects == ['stop', 'cleanup']
    assert v.helper.lifecycle_result['outcome'] == 'partial_cleanup'
    assert 'un-revoked connector trust state and persisted sidecar state' in v.helper.lifecycle_result['residue']


@pytest.mark.parametrize('category', ['ready-restart-failed-turn-off', 'activation-retry-later', 'activation-prepared-retry', 'activation-unverified'])
def test_thr327_native_terminal_preserves_lifecycle_category(category: str) -> None:
    path = Path(__file__).resolve().parents[1] / 'packaging/linux/desktop/connection_contract.py'
    spec = importlib.util.spec_from_file_location('thr327_native_contract', path)
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    frame = dict(method='Enable', correlation=dict(serial=1, owner=':1.100'), outcome='failed', category=category)
    assert native.enable_terminal_frame(json.dumps(frame)) == frame
    protocol = native.Protocol(path.parents[3] / 'protocol/native-connection-bridge.v1.json')
    failure = dict(code='enablePreparationFailed', effect='unknown', recovery='nativeRecovery', category=category)
    protocol.validate(failure, protocol.schema['$defs']['preparationError'])


@pytest.mark.parametrize('phase', ['none', 'issued', 'expired', 'minting', 'encoding', 'pairing',
                                  'refused', 'uncertain', 'recovered', 'unsafe', 'changed'])
def test_thr327_invite_journal_status_after_restart(invite_mount: Any, monkeypatch: pytest.MonkeyPatch,
                                                    phase: str) -> None:
    v = invite_mount
    if phase == 'none':
        v.journal.unlink()
    elif phase == 'issued':
        record = v.record()
        record['expires_at'] = int(time.time()) + 120
        v.journal.write_text(json.dumps(record))
    elif phase == 'unsafe':
        v.journal.chmod(0o644)
    elif phase not in ('issued', 'changed'):
        record = v.record()
        record['outcome'] = 'issued' if phase == 'expired' else phase
        if phase == 'expired':
            record['expires_at'] = time.time() - 1
        v.journal.write_text(json.dumps(record))
    before = {p: p.read_bytes() for p in v.journal.parent.iterdir()}
    trust = v.trust.snapshot()
    if phase == 'changed':
        original = v.child._config
        calls = []
        def config(uid: int) -> tuple:
            token, value = original(uid)
            calls.append(True)
            return ({**token, 'operation': 'e' * 32} if len(calls) > 1 else token), value
        monkeypatch.setattr(v.child, '_config', config)
    expected = json.dumps({k: v.token[k] for k in ('uid', 'generation', 'operation')},
                          sort_keys=True, separators=(',', ':'))
    commit = Mock(side_effect=AssertionError('status must not request commit'))
    if phase in ('unsafe', 'changed'):
        with pytest.raises(Exception):
            v.child.dispatch('IssueInvite', 1000, 'status', expected,
                             deadline=time.monotonic() + 2, before_commit=commit)
    else:
        result = v.child.dispatch('IssueInvite', 1000, 'status', expected,
                                 deadline=time.monotonic() + 2, before_commit=commit)
        assert result == dict(invite=phase, expires_at=int(v.record()['expires_at']) if phase == 'issued' else None)
        assert set(result) == {'invite', 'expires_at'}
        assert not hasattr(v.helper, 'invite_observation'), 'observation must survive a fresh helper'
        from runtime.remote_access.helper_generation import HomeLifecycleClient
        transport = HomeLifecycleClient('IssueInvite', 1000)
        monkeypatch.setattr(transport, '_call', lambda step, binding, remaining:
            v.child.dispatch('IssueInvite', 1000, step, binding,
                             deadline=time.monotonic() + remaining, before_commit=commit))
        v.reader.invite_status = transport.invite_status
        observed = SimpleNamespace(generation=7, operation='b' * 32, release_uid=1000, phase='ready')
        v.helper.generations = SimpleNamespace(current_generation=lambda _: observed)
        v.helper.control.status = lambda: SimpleNamespace(owned=True, release_uid=1000, ready=True)
        monkeypatch.setattr(v.h.threading, 'Thread', lambda target, **kw: SimpleNamespace(start=target))
        monkeypatch.setattr(v.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
        v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
        reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
        v.message.new_method_reply = lambda: reply
        v.helper.connection.send_message = Mock()
        v.helper._status_v2(v.message, ':1.42')
        wire = v.helper.connection.send_message.call_args.args[0].body.unpack()[0]
        public = json.loads(wire)
        assert public['invite'] == dict(state=phase, age_seconds=0, deadline_utc_seconds=result['expires_at'])
        assert public['cleanup'] == dict(state='unknown', age_seconds=None), 'journal is not cleanup proof'
        assert set(public) == {'version', 'setup', 'runtime', 'invite', 'address', 'policy', 'cleanup'}
    assert {p: p.read_bytes() for p in v.journal.parent.iterdir()} == before
    assert v.trust.snapshot() == trust and not v.events and not v.control.calls
    assert not commit.called and len(v.original.calls) == 1, 'no mint, cleanup, lock or commit'


@pytest.mark.parametrize('state', ['likely_blocked', 'unverified', 'clear'])
def test_thr327_firewall_public_preflight(mount: Any, state: str) -> None:
    v = mount
    v.reader.firewall_status.return_value = state
    v.message.get_member = lambda: 'Enable'
    v.helper._dispatch(v.message)
    assert not v.helper._error.called
    assert v.helper.inflight is not None and v.helper.authority.call.called
    v.reader.firewall_status.assert_not_called()
    assert not v.reader.effect.called and v.effects == []
    assert not v.helper.audit.path.exists()


@pytest.mark.parametrize('state', ['likely_blocked', 'unverified', 'clear', 'unknown',
                                  'timeout', 'error', 'short-budget', 'short-budget-ports'])
def test_thr327_firewall_ready_status(mount: Any, monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    from runtime.remote_access import helper_generation as generation
    v = mount
    v.helper.generations = SimpleNamespace(current_generation=lambda _: None)
    v.helper.control.status = lambda: v.h.Snapshot(9, 1000, True, 'ready', True, None, ())
    v.helper.cursors = {}
    v.message.get_member = lambda: 'StatusV2'
    native_timer, timers = v.h.threading.Timer, []
    def timer(*args: Any, **kwargs: Any) -> Any:
        # Timer initializes its Thread base dynamically; the mount runs the
        # observation worker synchronously, but the watchdog must remain real.
        with monkeypatch.context() as patch:
            patch.setattr(v.h.threading, 'Thread', REAL_THREAD)
            value = native_timer(*args, **kwargs)
        timers.append(value)
        return value
    monkeypatch.setattr(v.h.threading, 'Timer', timer)
    monkeypatch.setattr(v.h.threading, 'Thread', lambda target, args=(), **kw:
                        SimpleNamespace(start=lambda: target(*args)))
    def policy_status(remaining: float) -> dict:
        if state in ('short-budget', 'short-budget-ports'):
            time.sleep(1.65)  # Earlier observations leave too little advice time.
        return {'policy': 'current'}
    v.reader.policy_status = Mock(side_effect=policy_status)
    ports = {'28443/tcp': 'added', '23478/udp': 'added'}
    if state == 'short-budget-ports':
        v.reader.setup_status.return_value = {'setup': 'ready', 'ports': ports}
    budgets = []
    def child(command: tuple, **options: Any) -> Any:
        assert command == generation.LIFECYCLE_COMMAND
        assert json.loads(options['input'])['step'] == 'firewall'
        budgets.append(options['timeout'])
        if state == 'timeout':
            time.sleep(options['timeout'])
            raise subprocess.TimeoutExpired(command, options['timeout'])
        if state == 'error':
            raise OSError('synthetic private diagnostic')
        return SimpleNamespace(returncode=0, stdout=json.dumps({'firewall': state}).encode())
    monkeypatch.setattr(generation.subprocess, 'run', child)
    v.reader.firewall_status.side_effect = generation.HomeLifecycleClient('Enable', 1000).firewall_status
    v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
    v.message.new_method_reply = lambda: reply
    v.helper.connection.send_message = Mock()
    v.helper._reply = v.h.RemoteAccessHelper._reply.__get__(v.helper)
    started = time.monotonic()
    try:
        v.helper._dispatch(v.message)
    finally:
        for value in timers:
            value.cancel()
            value.join()
    assert not v.helper._error.called, v.helper._error.call_args_list
    assert v.helper.connection.send_message.call_count == 1
    assert time.monotonic() - started < 2.0
    result = json.loads(reply.body.unpack()[0])
    assert result['version'] == 2
    assert result['setup']['state'] == 'ready' and result['runtime']['state'] == 'available'
    assert result['policy']['state'] == 'current'
    if state == 'short-budget-ports':
        assert result['firewall'] == {'state': 'unverified', 'age_seconds': 0, 'ports': ports}
    elif state in ('unknown', 'timeout', 'error', 'short-budget'):
        assert 'firewall' not in result
    else:
        assert result['firewall'] == {'state': state, 'age_seconds': 0}
    if state in ('short-budget', 'short-budget-ports'):
        v.reader.firewall_status.assert_not_called()
        assert budgets == []
    else:
        assert len(budgets) == 1 and 0 < budgets[0] <= 1.7
    assert v.helper.status_worker is None
    assert not v.helper.authority.call.called and not v.reader.effect.called
    assert not v.helper.audit.path.exists()


@pytest.mark.parametrize('state', ['unknown', 'unverified', 'clear', 'likely_blocked', 'error', 'short-budget'])
def test_thr327_firewall_ambiguous_does_not_veto(mount: Any, state: str) -> None:
    v = mount
    clock = [100.0]
    v.helper.clock = lambda: clock[0]
    v.reader.firewall_status.return_value = state
    if state == 'error':
        v.reader.firewall_status.side_effect = OSError('synthetic private diagnostic')
    def effect(*args: Any, **kwargs: Any) -> dict:
        v.reader.firewall_status.assert_not_called()
        if state == 'short-budget':
            clock[0] = 576.0
        return {'outcome': 'ready', 'residue': []}
    v.reader.effect.side_effect = effect
    v.message.get_member = lambda: 'Enable'
    v.admit()
    assert v.helper.lifecycle_result['outcome'] == 'ready'
    expected = 'unverified' if state == 'error' else state
    if expected in ('unknown', 'short-budget'):
        assert 'firewallWarning' not in v.helper.lifecycle_result
        if state == 'short-budget':
            v.reader.firewall_status.assert_not_called()
    else:
        assert v.helper.lifecycle_result['firewallWarning'] == expected
    assert not v.helper._error.called and v.reader.effect.call_count == 1


@pytest.mark.parametrize('case', [
    'stock', 'stock-live-input-allow', 'inactive', 'both-user-allows', 'both-user-allows-custom', 'inactive-custom',
    'before-lan', 'after-lan', 'multiport', 'broad', 'other-chain',
    'unreadable-before', 'unreadable-after', 'oversized-before', 'oversized-after',
])
def test_thr327_firewall_rule_files_enable(mount: Any, ufw_rules: dict[str, Path],
                                         monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    """Public Enable completes; incomplete firewall evidence only advises."""
    from runtime.remote_access.host_firewall import inspect_ufw
    v = mount
    if case in ('before-lan', 'after-lan', 'multiport', 'broad', 'other-chain', 'both-user-allows-custom', 'inactive-custom'):
        name = 'after.rules' if case == 'after-lan' else 'before.rules'
        chain = 'ufw-after-input' if case == 'after-lan' else 'ufw-before-input'
        if case == 'multiport':
            rules = f'-A {chain} -p tcp -m multiport --dports 443,28443 -j ACCEPT\n'
        elif case == 'broad':
            rules = f'-A {chain} -j ACCEPT\n'
        elif case == 'other-chain':
            rules = ':custom-input - [0:0]\n-A custom-input -j ACCEPT\n'
        else:
            rules = (f'-A {chain} -s 192.168.1.0/24 -p tcp --dport 28443 -j ACCEPT\n'
                     f'-A {chain} -s 192.168.1.0/24 -p udp --dport 23478 -j ACCEPT\n')
        path = ufw_rules[name]
        path.write_text(path.read_text().replace('COMMIT', rules + 'COMMIT'))
    elif case.startswith('oversized-'):
        ufw_rules[case.split('-')[1] + '.rules'].write_bytes(b'#' + b'x' * 65536)
    elif case.startswith('unreadable-'):
        unreadable = '/etc/ufw/' + case.split('-')[1] + '.rules'
        native_open = os.open
        def deny_read(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if str(path) == unreadable:
                raise PermissionError('synthetic private diagnostic')
            return native_open(path, flags, *args, **kwargs)
        monkeypatch.setattr(os, 'open', deny_read)
    def run(argv: tuple, **kwargs: Any) -> Any:
        assert argv == ('/usr/sbin/ufw', 'status', 'verbose')
        # TASK-19365's upstream formatter only lists ufw-user-* chains. A live
        # INPUT allow installed by after.init/another owner yields these same
        # bytes and stock files; no live firewall is executed by this fixture.
        raw = b'Status: active\nDefault: deny (incoming), allow (outgoing), deny (routed)\n'
        if case in ('inactive', 'inactive-custom'):
            raw = b'Status: inactive\n'
        elif case in ('both-user-allows', 'both-user-allows-custom'):
            raw += b'To  Action  From\n--  ------  ----\n28443/tcp  ALLOW IN  Anywhere\n23478/udp  ALLOW IN  Anywhere\n'
        return SimpleNamespace(returncode=0, stdout=raw)
    monkeypatch.setattr(subprocess, 'run', run)
    observed = []
    def firewall_status(remaining: float) -> str:
        state = inspect_ufw(timeout=remaining)
        observed.append(state)
        return state
    v.reader.firewall_status = firewall_status
    def effect(*args: Any, **kwargs: Any) -> dict:
        assert observed == [], 'firewall inspection must follow settled effects'
        return {'outcome': 'ready', 'residue': []}
    v.reader.effect.side_effect = effect
    v.message.get_member = lambda: 'Enable'
    before = {name: path.read_bytes() for name, path in ufw_rules.items()}
    v.admit()
    expected = ('likely_blocked' if case in ('stock', 'stock-live-input-allow') else
                'clear' if case in ('inactive', 'inactive-custom', 'both-user-allows') else 'unverified')
    assert observed == [expected]
    assert v.helper.lifecycle_result == {'outcome': 'ready', 'residue': [], 'firewallWarning': expected}
    assert v.helper.inflight is None and v.helper.authority.call.called
    assert not v.helper._error.called
    assert {name: path.read_bytes() for name, path in ufw_rules.items()} == before
    assert v.reader.effect.call_count == 1 and not v.effects


@pytest.mark.parametrize('method', ['Status', 'StatusV2'])
@pytest.mark.parametrize('case', ['failed', 'clean', 'receipt', 'unsafe'])
def test_replace_failed_status_survives_unrecognized_path(
        composition: Any, mount: Any, monkeypatch: pytest.MonkeyPatch, method: str, case: str) -> None:
    from scripts.test_home_activation_backend import corrupt_composition
    v, m = composition, mount
    if case == 'receipt':
        expected = v.lifecycle.capture('Enable', os.getuid())
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
            deadline=time.monotonic() + 480)['outcome'] == 'ready'
    elif case != 'clean':
        corrupt_composition(v, case)
    eligible = case == 'failed'
    m.helper.connection.call_sync.return_value = Variant('', (os.getuid(),))
    m.helper.control = m.h.ControlClient(str(v.root / 'absent-connector.sock'))
    m.helper.cursors = {}
    m.helper.generations = SimpleNamespace(current_generation=Mock(return_value=None))
    m.reader.current_generation.side_effect = lambda remaining: v.lifecycle.capture('Enable', os.getuid())
    m.reader.setup_status.side_effect = lambda remaining: v.lifecycle.setup_status(os.getuid())
    m.reader.replacement_status = Mock(side_effect=lambda remaining:
        v.lifecycle.dispatch('ReplaceFailed', os.getuid(), 'status', None)['can_replace_failed'])
    m.message.get_member = lambda: method
    monkeypatch.setattr(m.h.threading, 'Thread', lambda target, args=(), **kw:
        SimpleNamespace(start=lambda: target(*args)))
    monkeypatch.setattr(m.h.threading, 'Timer', lambda *args: SimpleNamespace(start=lambda: None, cancel=lambda: None))
    m.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    reply = SimpleNamespace(set_body=lambda body: setattr(reply, 'body', body))
    m.message.new_method_reply = lambda: reply
    m.message.new_method_error_literal = Mock()
    m.helper.connection.send_message = Mock()
    m.helper._reply = m.h.RemoteAccessHelper._reply.__get__(m.helper)
    m.helper._error = m.h.RemoteAccessHelper._error.__get__(m.helper)
    before, calls = staged_inventory(v.fixture), list(v.calls)
    m.helper._dispatch(m.message)
    if method == 'Status' and case == 'unsafe':
        m.message.new_method_error_literal.assert_called_once()
    else:
        m.message.new_method_error_literal.assert_not_called()
        frame = json.loads(reply.body.unpack()[0])
        if method == 'StatusV2':
            assert frame['can_replace_failed'] is eligible
            expected_phase = {'failed': 'failed', 'clean': 'off', 'receipt': 'runtime_unavailable', 'unsafe': 'setup_unverified'}[case]
            assert frame['setup'] == dict(state=expected_phase, age_seconds=0)
            assert frame['runtime'] == dict(state='unavailable', age_seconds=0)
        else:
            assert frame == dict(phase='off' if case == 'clean' else 'failed', ready=False, devices=[], pending=None, selected=None)
    if eligible:
        m.reader.current_generation.assert_not_called()  # Never capture Enable for eligibility.
        m.reader.setup_status.assert_not_called()
    m.helper.authority.call.assert_not_called()
    assert staged_inventory(v.fixture) == before and v.calls == calls
    assert not m.helper.audit.path.exists()


@pytest.mark.parametrize('cut,pending_property', [
    ('backend-kill', 'Job'), ('deadline', 'ControlPID'),
    ('caller-refusal', 'MainPID'), ('successful-reply', 'ControlGroup'),
    ('parent-kill', 'Job'), ('settlement-file-fsync', 'Job'),
    ('settlement-rename', 'Job'), ('settlement-directory-fsync', 'Job'),
    ('settlement-create', 'Job'), ('settlement-chown', 'Job'), ('settlement-chmod', 'Job'),
    ('settlement-partial-write', 'Job'), ('settlement-after-file-fsync', 'Job'),
    ('settlement-after-rename', 'Job'), ('settlement-after-directory-fsync', 'Job')])
def test_refresh_public_holder_custody(refresh_composition: Any, mount: Any,
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cut: str, pending_property: str) -> None:
    """R7-W/D10: mounted slot and flock outlive real producers and PID-1 work.

    Observable: a pending exact-unit job retains the public slot and directory
    flock after native reaping; neither rollback marker nor late native write
    appears, and final release follows positive external job wait. Credible
    regressions: direct-child kill/slot release, omit holder unit settlement,
    or reap only the native direct child. Existing worker_lifetime observes the
    native flock only, not this public transport/slot or owned-unit jobs. The
    backend job table separately owns compensation ordering. No production
    seam: temporary root, fixed executable/native observations are test-side.
    """
    import signal
    import ctypes
    from runtime.remote_access import home_address_refresh as refresh
    v, host = mount, refresh_composition
    # Produce a real retained operation and complete config via the real owner.
    assert host.refresh_call() == {'outcome': 'complete'}
    # This direct-owner fixture has no native producers. Seed only its known
    # settled prestate; the subprocess below must write its OWN real proof.
    refresh._write_holder(host.io, dict(format='home-refresh-custody@1', owner='1' * 32,
        state='settled', record=refresh._holder_digest(host.io)), expected=None)
    gate, pids, effect, worker_pid, observed, settled, job_effect, holder_pid, parent_pid = (
        tmp_path / name for name in ('gate', 'pids', 'effect', 'worker-pid',
                                    'observed', 'settled', 'job-effect', 'holder-pid', 'parent-pid'))
    descendant = ("import fcntl,os,pathlib; "
        f"pathlib.Path({str(pids)!r}).write_text(str(os.getpid())); "
        f"g=open({str(gate)!r},'w'); fcntl.lockf(g,fcntl.LOCK_EX); "
        f"pathlib.Path({str(effect)!r}).write_text('late native write')")
    command = ("import pathlib,subprocess,sys,time; "
        f"child=subprocess.Popen([sys.executable,'-I','-c',{descendant!r}]); "
        f"p=pathlib.Path({str(pids)!r}); "
        "\nwhile not p.exists(): time.sleep(.005)\n"
        + ("child.wait(); " if cut in ('backend-kill', 'deadline', 'parent-kill') else '')
        + "print('native finished',flush=True)")
    # The holder/worker/group implementation remains production code. Only the
    # native executable and authoritative systemd observation are substituted.
    diagnostic = tmp_path / 'holder-diagnostic'
    proof_gate, proof_observed, proof_durable = (tmp_path / name for name in
        ('proof-gate', 'proof-observed', 'proof-durable'))
    script = f"""
import errno,fcntl,json,os,pathlib,stat,sys,time
os.dup2(os.open({str(diagnostic)!r},os.O_WRONLY|os.O_CREAT,0o600),2)
from types import SimpleNamespace
sys.path.insert(0,{str(Path(__file__).resolve().parents[1])!r})
from runtime.remote_access.installer import ManagedInstaller
from runtime.remote_access.home_address_refresh import hold_refresh,run_native
from runtime.remote_access.helper_invite import confirm
request=json.loads(sys.stdin.buffer.readline())
root=pathlib.Path({str(host.root)!r})
if {cut!r}.startswith('settlement-'):
    original_fsync,original_replace,failed=os.fsync,os.replace,[]
    # An older settled proof can exist during pre-publication temp retirement.
    published=[]
    original_open,original_chown,original_chmod,original_fdopen=os.open,os.fchown,os.fchmod,os.fdopen
    proof=root/'var/lib/happyranch-remote-access/home-refresh-custody.json'
    pending=proof.with_name('.'+proof.name+'.pending')
    def state(path):
        return path.exists() and b'"state":"settled"' in path.read_bytes()
    def fault():
        failed.append(True)
        pathlib.Path({str(proof_observed)!r}).write_text('settlement receipt IO pending')
        with open({str(proof_gate)!r},'w') as gate:
            fcntl.lockf(gate,fcntl.LOCK_EX)
        raise OSError(errno.EIO,'synthetic settlement receipt IO failure')
    def running():
        return proof.exists() and b'"state":"running"' in proof.read_bytes()
    def is_pending(fd):
        return pathlib.Path(os.readlink('/proc/self/fd/'+str(fd)))==pending
    def open_file(path,flags,*args,**kw):
        if not failed and {cut!r}=='settlement-create' and path==pending.name and flags & os.O_CREAT and running(): fault()
        return original_open(path,flags,*args,**kw)
    def chown(fd,*args):
        if not failed and {cut!r}=='settlement-chown' and is_pending(fd) and running(): fault()
        return original_chown(fd,*args)
    def chmod(fd,*args):
        if not failed and {cut!r}=='settlement-chmod' and is_pending(fd) and running(): fault()
        return original_chmod(fd,*args)
    class Partial:
        def __init__(self,stream): self.stream=stream
        def __enter__(self): return self
        def __exit__(self,*args): return self.stream.__exit__(*args)
        def __getattr__(self,name): return getattr(self.stream,name)
        def write(self,data):
            if not failed and b'"state":"settled"' in data:
                self.stream.write(data[:len(data)//2]); self.stream.flush(); fault()
            return self.stream.write(data)
    def fdopen(fd,*args,**kw):
        stream=original_fdopen(fd,*args,**kw)
        return Partial(stream) if {cut!r}=='settlement-partial-write' and is_pending(fd) else stream
    def fsync(fd):
        directory=stat.S_ISDIR(os.fstat(fd).st_mode)
        if not failed and (({cut!r}=='settlement-file-fsync' and not directory and state(pending))
                or ({cut!r}=='settlement-directory-fsync' and directory and published and state(proof))): fault()
        result=original_fsync(fd)
        if not failed and (({cut!r}=='settlement-after-file-fsync' and not directory and state(pending))
                or ({cut!r}=='settlement-after-directory-fsync' and directory and published and state(proof))): fault()
        if failed and directory and state(proof):
            pathlib.Path({str(proof_durable)!r}).write_text('settled receipt parent fsynced after retry')
        return result
    def replace(src,dst,**kw):
        if not failed and {cut!r}=='settlement-rename' and dst==proof.name and state(pending): fault()
        result=original_replace(src,dst,**kw)
        if dst==proof.name: published.append(True)
        if not failed and {cut!r}=='settlement-after-rename' and dst==proof.name and state(proof): fault()
        return result
    os.open,os.fchown,os.fchmod,os.fdopen=open_file,chown,chmod,fdopen
    os.fsync,os.replace=fsync,replace
def properties(name,keys):
    values=dict(LoadState='loaded',FragmentPath=str(root/'etc/systemd/system'/name),
        DropInPaths='',NeedDaemonReload='no',ActiveState='inactive',SubState='dead',
        Job='',MainPID='0',ControlPID='0',ControlGroup='')
    if name=='happyranch-connector.service' and not pathlib.Path({str(settled)!r}).exists():
        values[{pending_property!r}]={{'Job':'73 /org/freedesktop/systemd1/job/73',
            'MainPID':'12345','ControlPID':'12346',
            'ControlGroup':'/system.slice/happyranch-connector.service'}}[{pending_property!r}]
        pathlib.Path({str(observed)!r}).write_text('pending exact owned unit')
    return {{k:values[k] for k in keys}}
io=ManagedInstaller(root=root,root_owner={(os.getuid(),os.getgid())!r},layout='deb',
    manager=SimpleNamespace(show_properties=properties),run=lambda *a,**kw:(1,'unavailable'))
pathlib.Path({str(holder_pid)!r}).write_text(str(os.getpid()))
def dispatch():
    pathlib.Path({str(worker_pid)!r}).write_text(str(os.getpid()))
    confirm(request['deadline'])
    code,out=run_native([sys.executable,'-I','-c',{command!r}],timeout=5,
        deadline=request['deadline'],custody_fd=io._home_refresh_custody_fd)
    assert code==0
    confirm(request['deadline'])
    print('{{"outcome":"complete"}}',flush=True)
    return 0
raise SystemExit(hold_refresh(io,request['deadline'],dispatch))
"""
    if cut == 'parent-kill':
        # This intermediate public transport is the holder's real parent. The
        # mounted helper above it must retain its slot when that parent dies.
        script = f"""
import json,os,pathlib,sys
sys.path.insert(0,{str(Path(__file__).resolve().parents[1])!r})
from runtime.remote_access.helper_invite import effect,confirm
r=json.loads(sys.stdin.buffer.readline())
pathlib.Path({str(parent_pid)!r}).write_text(str(os.getpid()))
value=effect((sys.executable,'-I','-c',{script!r}),r,lambda:confirm(r['deadline']))
print(json.dumps(dict(result='settled',outcome=value['outcome'])),flush=True)
"""
    libc, previous = ctypes.CDLL(None, use_errno=True), ctypes.c_int()
    if cut == 'parent-kill':
        assert libc.prctl(37, ctypes.byref(previous), 0, 0, 0) == 0
        assert libc.prctl(36, 1, 0, 0, 0) == 0
    process = subprocess.Popen([sys.executable, '-I', '-c',
        'import pathlib,time; time.sleep(.15); '
        f'pathlib.Path({str(job_effect)!r}).write_text("owned job finished")'],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    v.message.get_member = lambda: 'RefreshHomeAddress'
    calls, errors = [], []
    def transport(expected: str, deadline: float, commit: Any) -> dict:
        def live() -> None:
            calls.append(True)
            commit()
            if cut == 'caller-refusal' and len(calls) == 2:
                v.helper.cancelled = True
                raise ValueError('caller gone')
        return v.h._helper_invite.effect((sys.executable, '-I', '-c', script),
            dict(method='RefreshHomeAddress', deadline=time.monotonic() + (.8 if cut == 'deadline' else 5)), live)
    v.reader.refresh_address = Mock(side_effect=transport)
    def invoke() -> None:
        try: v.admit()
        except BaseException as error: errors.append(repr(error))
    thread = REAL_THREAD(target=invoke)
    directory = os.open(host.path('/var/lib/happyranch-remote-access'), os.O_RDONLY | os.O_DIRECTORY)
    try:
        with gate.open('w') as lock, proof_gate.open('w') as proof_lock:
            fcntl.lockf(lock, fcntl.LOCK_EX)
            fcntl.lockf(proof_lock, fcntl.LOCK_EX)
            thread.start()
            until = time.monotonic() + 5
            while not pids.exists():
                assert time.monotonic() < until and thread.is_alive(), (
                    errors, v.helper.lifecycle_result, v.reader.refresh_address.mock_calls,
                    diagnostic.read_text() if diagnostic.exists() else 'no holder diagnostic')
                time.sleep(.005)
            if cut == 'backend-kill':
                os.kill(int(worker_pid.read_text()), signal.SIGKILL)
            if cut == 'parent-kill':
                os.kill(int(parent_pid.read_text()), signal.SIGKILL)
            while not observed.exists():
                assert time.monotonic() < until and (thread.is_alive() or cut == 'parent-kill'), errors
                time.sleep(.005)
            # The ordinary operation deadline has expired in the deadline row;
            # the holder performs read-only settlement, retaining both owners.
            assert v.helper.inflight is not None
            if cut != 'parent-kill': assert v.helper.lifecycle_result is None
            running = refresh._holder_record(host.io)
            assert running['state'] == 'running' and running['owner'] != '1' * 32
            with pytest.raises(BlockingIOError):
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            assert not effect.exists()
            assert process.wait(timeout=2) == 0 and job_effect.read_text() == 'owned job finished'
            settled.write_text('positively waited owned job')
            if cut.startswith('settlement-'):
                while not proof_observed.exists():
                    assert time.monotonic() < until and thread.is_alive(), errors
                    time.sleep(.005)
                assert v.helper.inflight is not None and v.helper.lifecycle_result is None
                assert not proof_durable.exists() and not effect.exists()
                with pytest.raises(BlockingIOError):
                    fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.lockf(proof_lock, fcntl.LOCK_UN)
            thread.join(5)
            assert not thread.is_alive() and not errors
            assert (v.helper.inflight is None) == (cut != 'parent-kill')
            assert v.helper.lifecycle_result == dict(outcome='complete' if
                cut == 'successful-reply' or cut.startswith('settlement-') else 'uncertain')
            if cut.startswith('settlement-'):
                assert proof_durable.exists(), 'slot released before settlement record durability'
                assert proof_durable.read_text() == 'settled receipt parent fsynced after retry'
            if cut == 'parent-kill':
                # Positively reap this exact adopted holder; a PID's absence
                # would not establish either custody settlement or cleanup.
                until = time.monotonic() + 2
                while True:
                    waited, status = os.waitpid(int(holder_pid.read_text()), os.WNOHANG)
                    if waited:
                        assert os.waitstatus_to_exitcode(status) == 0
                        break
                    assert time.monotonic() < until, 'orphaned holder did not settle'
                    time.sleep(.005)
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            proof = refresh._holder_record(host.io)
            assert proof == dict(running, state='settled', record=refresh._holder_digest(host.io))
            assert stat.S_IMODE(host.path('/var/lib/happyranch-remote-access/home-refresh-custody.json').stat().st_mode) == 0o600
            fcntl.lockf(lock, fcntl.LOCK_UN)
        time.sleep(.05)
        assert not effect.exists(), 'native descendant wrote after settlement/slot release'
    finally:
        settled.write_text('test cleanup: settled')
        if process.poll() is None: process.kill()
        process.wait()
        if thread.ident is not None:
            thread.join(6)
            assert not thread.is_alive(), 'public refresh holder did not settle during test cleanup'
        if cut == 'parent-kill':
            # On an assertion failure, first unblock and positively wait the
            # known holder; restore only this test's subreaper setting.
            if holder_pid.exists():
                try: os.waitpid(int(holder_pid.read_text()), 0)
                except ChildProcessError: pass
            assert libc.prctl(36, previous.value, 0, 0, 0) == 0
        os.close(directory)


@pytest.mark.parametrize('case', [
    'missing-frame', 'corrupt-frame', 'child-exit', 'complete', 'at-limit',
    'split-payload', 'split-newline', 'split-ready', 'extra-key', 'duplicate-key',
    'malformed', 'over-limit', 'extra-frame', 'partial-eof', 'not-started',
    'not-started-after-ready', 'not-started-extra', 'not-started-exit'])
def test_refresh_settlement_frame_controls_public_slot(mount: Any, case: str) -> None:
    """D10: only a bounded closed proof plus clean holder exit releases the slot.

    Observable: mounted slot/audit result after real fixed-child pipe transport.
    Regressions: discard a partial frame at expiry, accept extra/duplicate keys,
    oversized/trailing frames, or release after missing proof/nonzero exit.
    Extends the former three missing-proof rows; the native holder table owns
    descendant/unit settlement, while this table isolates framing and deadline
    transitions. No production seam: only the executable is test-side.
    """
    v = mount
    v.message.get_member = lambda: 'RefreshHomeAddress'
    frame = '{"result":"settled","outcome":"complete"}\n'
    output = {
        'missing-frame': '', 'corrupt-frame': '{"outcome":"complete"}\n',
        'extra-key': '{"result":"settled","outcome":"complete","extra":true}\n',
        'duplicate-key': '{"result":"settled","result":"settled","outcome":"complete"}\n',
        'malformed': '{bad json}\n', 'extra-frame': frame + frame,
        'partial-eof': frame[:-2],
        'not-started': '{"result":"not_started"}\n',
        'not-started-after-ready': '{"result":"ready"}\n{"result":"not_started"}\n',
        'not-started-extra': '{"result":"not_started","extra":true}\n',
        'not-started-exit': '{"result":"not_started"}\n',
    }.get(case, frame)
    if case in ('at-limit', 'over-limit'):
        output = frame[:-1] + ' ' * ((4096 if case == 'at-limit' else 4097) - len(frame)) + '\n'
    if case.startswith('split-'):
        output = ('{"result":"ready"}\n' + frame) if case == 'split-ready' else frame
        split = len('{"result":') if case != 'split-newline' else len(frame) - 1
        writer = (f'os.write(1,{output[:split].encode()!r}); '
                  'time.sleep(max(0,r["deadline"]-time.monotonic())+.05); '
                  f'os.write(1,{output[split:].encode()!r}); ')
    else:
        writer = f'os.write(1,{output.encode()!r}); '
    script = ('import json,os,signal,sys,time; '
              'signal.signal(signal.SIGTERM,lambda *a:None); '
              'r=json.loads(sys.stdin.buffer.readline()); ' + writer
              + f'raise SystemExit({1 if case in ("child-exit", "not-started-exit") else 0})')
    v.reader.refresh_address = Mock(side_effect=lambda expected, deadline, commit:
        v.h._helper_invite.effect((sys.executable, '-I', '-c', script),
            dict(method='RefreshHomeAddress', deadline=time.monotonic()+.6), commit))
    v.admit()
    accepted = case in ('complete', 'at-limit', 'split-payload', 'split-newline', 'split-ready', 'not-started')
    assert (v.helper.inflight is None) is accepted, 'slot must follow exact closed settlement proof'
    assert v.helper.lifecycle_result == dict(
        outcome='refused' if case == 'not-started' else
                'complete' if case in ('complete', 'at-limit') else 'uncertain')
    assert v.helper.exit_requested
    if not accepted:
        with pytest.raises(v.h.Refused, match='busy'):
            v.helper._start_lifecycle(v.message)


@pytest.mark.parametrize('cut', ['custody', 'lock', 'first-pipe', 'second-pipe', 'fork',
    'receipt-create', 'receipt-chown', 'receipt-chmod', 'receipt-partial-write',
    'receipt-file-fsync', 'receipt-after-file-fsync', 'receipt-rename', 'receipt-after-rename',
    'receipt-directory-fsync', 'receipt-after-directory-fsync',
    'receipt-pending-unlink', 'receipt-pending-fsync'])
def test_refresh_pre_fork_refusal_releases_only_its_invocation(
        refresh_composition: Any, mount: Any, tmp_path: Path, cut: str) -> None:
    """D0/R3: a positively unstarted producer returns refusal without effects.

    Observe the mounted terminal/slot, unchanged complete protected inventory,
    and absent dispatch marker across real child setup. Removing the explicit
    pre-fork proof permanently seals the otherwise safe namespace; accepting
    generic EOF would instead violate the existing missing-proof table. That
    table owns post-fork uncertainty, while the real-holder table owns lifetime.
    Only syscall failures/native custody in the harmless test child are replaced;
    pending cleanup faults also prove an independent retry's no-producer receipt.
    No production seam or real host service/firewall operation.
    """
    host, v = refresh_composition, mount
    marker = tmp_path / 'unexpected-producer'
    injected = tmp_path / 'injected-fault'
    source = Path(__file__).resolve().parents[1]
    script = f'''
import errno,json,os,pathlib,sys,time
sys.path.insert(0,{str(source)!r})
from runtime.remote_access import home_address_refresh as refresh,helper_custody
from runtime.remote_access.installer import ManagedInstaller
request=json.loads(sys.stdin.buffer.readline())
root=pathlib.Path({str(host.root)!r})
def fail(*a,**kw): raise OSError(errno.EAGAIN,'synthetic setup failure')
if {cut!r}=='custody': helper_custody.Custody=fail
if {cut!r}=='fork': os.fork=fail
if {cut!r} in ('first-pipe','second-pipe'):
    original,calls=os.pipe2,[]
    def pipe(flags):
        calls.append(True)
        return fail() if len(calls)==(1 if {cut!r}=='first-pipe' else 2) else original(flags)
    os.pipe2=pipe
if {cut!r}.startswith('receipt-'):
    original_fsync,original_replace,failed=os.fsync,os.replace,[]
    published=[]
    original_open,original_chown,original_chmod,original_fdopen,original_unlink=os.open,os.fchown,os.fchmod,os.fdopen,os.unlink
    pending='.home-refresh-custody.json.pending'
    def fault():
        failed.append(True)
        pathlib.Path({str(injected)!r}).write_text({cut!r})
        raise OSError(errno.EIO,'synthetic receipt persistence failure')
    def is_pending(fd):
        return pathlib.Path(os.readlink('/proc/self/fd/'+str(fd))).name==pending
    def open_file(path,flags,*args,**kw):
        if not failed and {cut!r}=='receipt-create' and path==pending and flags & os.O_CREAT: fault()
        return original_open(path,flags,*args,**kw)
    def chown(fd,*args):
        if not failed and {cut!r}=='receipt-chown' and is_pending(fd): fault()
        return original_chown(fd,*args)
    def chmod(fd,*args):
        if not failed and {cut!r}=='receipt-chmod' and is_pending(fd): fault()
        return original_chmod(fd,*args)
    class Partial:
        def __init__(self,stream): self.stream=stream
        def __enter__(self): return self
        def __exit__(self,*args): return self.stream.__exit__(*args)
        def __getattr__(self,name): return getattr(self.stream,name)
        def write(self,data):
            self.stream.write(data[:len(data)//2]); self.stream.flush(); fault()
    def fdopen(fd,*args,**kw):
        stream=original_fdopen(fd,*args,**kw)
        return Partial(stream) if not failed and {cut!r}=='receipt-partial-write' and is_pending(fd) else stream
    def unlink(path,**kw):
        if not failed and {cut!r}=='receipt-pending-unlink' and path==pending: fault()
        return original_unlink(path,**kw)
    def fsync(fd):
        is_directory=__import__('stat').S_ISDIR(os.fstat(fd).st_mode)
        point='directory-fsync' if is_directory else 'file-fsync'
        publishing=bool(published) if is_directory else is_pending(fd)
        if not failed and ((publishing and {cut!r}=='receipt-'+point)
                or ({cut!r}=='receipt-pending-fsync' and is_directory)): fault()
        result=original_fsync(fd)
        if not failed and publishing and {cut!r}=='receipt-after-'+point: fault()
        return result
    def replace(src,dst,**kw):
        if not failed and {cut!r}=='receipt-rename' and dst=='home-refresh-custody.json': fault()
        result=original_replace(src,dst,**kw)
        if dst=='home-refresh-custody.json': published.append(True)
        if not failed and {cut!r}=='receipt-after-rename' and dst=='home-refresh-custody.json': fault()
        return result
    os.open,os.fchown,os.fchmod,os.fdopen,os.unlink=open_file,chown,chmod,fdopen,unlink
    os.fsync,os.replace=fsync,replace
    if {cut!r}.startswith('receipt-pending-'):
        path=root/'var/lib/happyranch-remote-access'/pending
        path.write_bytes(b'{{"format":'); path.chmod(0o600)
io=ManagedInstaller(root=root,root_owner={(os.getuid(),os.getgid())!r},layout='deb')
def dispatch():
    pathlib.Path({str(marker)!r}).write_text('producer was created')
    return 0
raise SystemExit(refresh.hold_refresh(io,request['deadline'],dispatch))
'''
    v.message.get_member = lambda: 'RefreshHomeAddress'
    v.message.get_serial = lambda: 17
    v.helper.connection.get_unique_name = lambda: ':1.100'
    v.helper.connection.emit_signal = Mock()
    v.reader.refresh_address = Mock(side_effect=lambda expected, deadline, commit:
        v.h._helper_invite.effect((sys.executable, '-I', '-c', script),
            dict(method='RefreshHomeAddress', deadline=time.monotonic()+2), commit))
    before = staged_inventory(host.fixture)
    directory = os.open(host.path('/var/lib/happyranch-remote-access'), os.O_RDONLY | os.O_DIRECTORY)
    try:
        if cut == 'lock':
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        v.admit()
        assert v.helper.inflight is None, 'a positively unstarted invocation must not seal the slot'
        assert v.helper.lifecycle_result == {'outcome': 'refused'}
        assert not marker.exists()
        if cut.startswith('receipt-'):
            assert injected.read_text() == cut, 'intended IO fault was not reached'
        after = staged_inventory(host.fixture)
        retiring = cut.startswith('receipt-pending-')
        if retiring:
            # Shared temp retirement now precedes creation of this holder.
            # A failed unlink retains the exact temp; a failed fsync can have
            # removed it. Neither path needs or may invent an original holder.
            proof_path = 'var/lib/happyranch-remote-access/home-refresh-custody.json'
            assert proof_path not in after
            pending_path = 'var/lib/happyranch-remote-access/.home-refresh-custody.json.pending'
            if cut == 'receipt-pending-unlink':
                pending = after.pop(pending_path)
                assert pending[-1] == b'{"format":' and stat.S_IMODE(pending[2]) == 0o600
                assert pending[3:6] == (os.getuid(), os.getgid(), 1)
            else:
                assert pending_path not in after
        if cut == 'fork' or (cut.startswith('receipt-') and not retiring):
            # A failed fork has no application effects. Its new durable
            # no-producer proof legitimately changes this file/parent only.
            proof_path = 'var/lib/happyranch-remote-access/home-refresh-custody.json'
            assert proof_path in after, 'no durable no-producer settlement'
            proof = host.io._json(after.pop(proof_path)[-1])
            assert proof['state'] == 'settled' and proof['record'] is None
        if cut == 'fork' or cut.startswith('receipt-'):
            parent = 'var/lib/happyranch-remote-access'
            assert after[parent][:6] == before[parent][:6]
            after[parent] = before[parent]
        assert after == before
        rows = [json.loads(line) for line in v.helper.audit.path.read_text().splitlines()]
        assert [row['stage'] for row in rows] == ['intent', 'outcome']
        assert rows[-1]['outcome'] == 'refused'
        v.reader.refresh_address.assert_called_once()
        v.helper._reply.assert_called_once_with(v.message, 'accepted')
        sent = v.helper.connection.emit_signal.call_args.args
        assert sent[:4] == (':1.42', v.h.OBJECT_PATH, v.h.INTERFACE, 'LifecycleCompleted')
        assert json.loads(sent[4].unpack()[0]) == dict(method='RefreshHomeAddress',
            correlation=dict(serial=17, owner=':1.100'), outcome='failed', category='refused')
        target = os.environ.get('REFRESH_TERMINAL_TRACE')
        if target:
            trace = Path(target)
            frames = json.loads(trace.read_text()) if trace.exists() else []
            frames.append(sent[4].unpack()[0])
            trace.write_text(json.dumps(frames) + '\n')

        if retiring:
            # A fresh invocation retires either residue and proves its own
            # failed fork durably. Run the same real holder with only the
            # existing fork fault, without dispatching a native producer.
            retry = subprocess.run([sys.executable, '-I', '-c', script.replace(repr(cut), repr('fork'))],
                input=json.dumps(dict(deadline=time.monotonic()+2)).encode(),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, check=False)
            assert (retry.returncode, retry.stdout, retry.stderr) == (0, b'{"result":"not_started"}\n', b'')
            proof = host.io._json(host.path('/' + proof_path).read_bytes())
            assert proof['state'] == 'settled' and proof['record'] is None
            assert not host.path('/' + pending_path).exists() and not marker.exists()
            retried = staged_inventory(host.fixture)
            retried.pop(proof_path)
            assert retried[parent][:6] == before[parent][:6]
            retried[parent] = before[parent]
            assert retried == before
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(directory, fcntl.LOCK_UN)
    finally:
        os.close(directory)


@pytest.mark.parametrize('case', ['legacy-absent', 'settled', 'running', 'missing-expected',
    'digest-drift', 'corrupt', 'mode', 'symlink', 'hardlink', 'pending-empty',
    'pending-partial', 'pending-mode', 'lost-reply', 'boot-nonterminal', 'boot-committed',
    'boot-rolled_back', 'boot-same', 'boot-missing', 'boot-malformed', 'boot-unreadable', 'boot-stored-missing',
    'boot-stored-malformed'])
def test_refresh_original_holder_receipt_controls_replacement(
        refresh_composition: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    """R7-I/L: replacement dispatch requires durable ORIGINAL settlement.

    Observe actual holder publication from legacy absence, restart after lost
    transport, exact journal binding and no replacement marker on uncertain or
    hostile evidence. Regression: accept running/absent-required/stale receipt,
    omit settled publication, or trust unsafe pending custody. The public-holder
    table owns live descendants/jobs; this row table owns persistence across
    independent helper processes. Only native unit properties/executable are
    synthetic; there is no production hook or real host systemd operation.
    """
    from runtime.remote_access import home_address_refresh as refresh, helper_invite
    host = refresh_composition
    boot = host.path('/proc/sys/kernel/random/boot_id')
    boot.parent.mkdir(parents=True, exist_ok=True)
    boot.write_text('11111111-1111-4111-8111-111111111111\n')
    marker = tmp_path / 'replacement-dispatched'
    source = Path(__file__).resolve().parents[1]
    script = f'''
import builtins,json,os,pathlib,sys
from types import SimpleNamespace
sys.path.insert(0,{str(source)!r})
from runtime.remote_access.home_address_refresh import hold_refresh
from runtime.remote_access.installer import ManagedInstaller
request=json.loads(sys.stdin.buffer.readline())
root=pathlib.Path({str(host.root)!r})
def properties(name,keys):
    values=dict(LoadState='loaded',FragmentPath=str(root/'etc/systemd/system'/name),
        DropInPaths='',NeedDaemonReload='no',ActiveState='inactive',SubState='dead',
        Job='',MainPID='0',ControlPID='0',ControlGroup='')
    return {{k:values[k] for k in keys}}
io=ManagedInstaller(root=root,root_owner={(os.getuid(),os.getgid())!r},layout='deb',
    manager=SimpleNamespace(show_properties=properties),run=lambda *a,**kw:(1,'unavailable'))
if request.get('drop_reply'):
    original=builtins.print
    def lost(*args,**kw):
        if args and '"result":"settled"' in str(args[0]): return
        original(*args,**kw)
    builtins.print=lost
def dispatch():
    pathlib.Path({str(marker)!r}).write_text('replacement dispatched')
    print('{{"outcome":"complete"}}',flush=True)
    return 0
raise SystemExit(hold_refresh(io,request['deadline'],dispatch))
'''
    command = (sys.executable, '-I', '-c', script)
    def invoke(*, drop: bool = False) -> dict:
        return helper_invite.effect(command, dict(method='RefreshHomeAddress',
            deadline=time.monotonic() + 3, drop_reply=drop), lambda: None)
    path = host.path('/var/lib/happyranch-remote-access/home-refresh-custody.json')
    pending = path.with_name('.' + path.name + '.pending')
    original = None
    if case != 'legacy-absent':
        if case == 'lost-reply':
            with pytest.raises(helper_invite.RefreshUnsettled): invoke(drop=True)
        else:
            assert invoke() == {'outcome': 'complete'}
        original = refresh._holder_record(host.io)
        assert original['state'] == 'settled' and original['record'] is None
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        marker.unlink()
    if case in ('missing-expected', 'digest-drift'):
        assert host.refresh_call() == {'outcome': 'complete'}
        assert refresh._holder_digest(host.io) is not None
    if case.startswith('boot-'):
        if case == 'boot-nonterminal':
            from scripts.test_home_activation_backend import Crash
            native = refresh.HomeAddressRefresh._render
            def interrupt(self: Any) -> Any:
                native(self)
                raise Crash()
            with monkeypatch.context() as fault:
                fault.setattr(refresh.HomeAddressRefresh, '_render', interrupt)
                with pytest.raises(Crash): host.refresh_call()
        elif case == 'boot-rolled_back':
            native = refresh.HomeAddressRefresh._verify
            def fail(self: Any, receipt: Any, *, old: bool) -> None:
                if not old: raise OSError('synthetic forward verification failure')
                native(self, receipt, old=old)
            with monkeypatch.context() as fault:
                fault.setattr(refresh.HomeAddressRefresh, '_verify', fail)
                assert host.refresh_call() == {'outcome': 'rolled_back'}
        else:
            assert host.refresh_call() == {'outcome': 'complete'}
        # Use the actual holder's boot binding, not a test-side decision. Its
        # journal advanced after running was published, as in a power loss.
        path.write_bytes(refresh._json(dict(original, state='running')))
        if case != 'boot-same': boot.write_text('22222222-2222-4222-8222-222222222222\n')
        if case == 'boot-missing': boot.unlink()
        if case == 'boot-unreadable': boot.chmod(0)
        if case == 'boot-malformed': boot.write_text('not-a-kernel-boot-id\n')
        if case in ('boot-stored-missing', 'boot-stored-malformed'):
            value = json.loads(path.read_bytes())
            if case == 'boot-stored-missing': value.pop('boot_id', None)
            else: value['boot_id'] = 'bad'
            path.write_bytes(refresh._json(value))
    if case == 'missing-expected': path.unlink()
    if case == 'running': path.write_bytes(refresh._json(dict(original, state='running')))
    if case == 'corrupt': path.write_bytes(b'{bad receipt')
    if case == 'mode': path.chmod(0o644)
    if case in ('symlink', 'hardlink'):
        foreign = tmp_path / 'foreign-proof'
        foreign.write_bytes(path.read_bytes())
        foreign.chmod(0o600)
        path.unlink()
        if case == 'symlink': path.symlink_to(foreign)
        else: os.link(foreign, path)
    if case.startswith('pending-'):
        pending.write_bytes(b'' if case == 'pending-empty' else b'{"format":')
        pending.chmod(0o644 if case == 'pending-mode' else 0o600)
    def inventory() -> Any:
        # Snapshot all protected application state. Exclude only the synthetic
        # kernel leaf whose permission/ctime this test changes deliberately;
        # production sees its actual denied mode for every read below.
        if case == 'boot-unreadable': boot.chmod(0o600)
        try:
            result = staged_inventory(host.fixture)
            if case == 'boot-unreadable': result.pop('proc/sys/kernel/random/boot_id')
            return result
        finally:
            if case == 'boot-unreadable': boot.chmod(0)
    if case.startswith('boot-'):
        expected_address = ('refreshing' if case == 'boot-same' else 'uncertain' if case == 'boot-nonterminal'
            else 'current' if case == 'boot-committed' else 'changed' if case == 'boot-rolled_back' else 'failed')
        readonly_before, readonly_calls = inventory(), list(host.calls)
        assert host.lifecycle.address_status(os.getuid()) == {'address': expected_address}
        assert inventory() == readonly_before and host.calls == readonly_calls
    before = inventory()
    refused = case in ('running', 'missing-expected', 'digest-drift', 'corrupt',
                       'mode', 'symlink', 'hardlink', 'pending-mode', 'boot-same', 'boot-missing',
                       'boot-malformed', 'boot-unreadable', 'boot-stored-missing', 'boot-stored-malformed')
    assert refresh.original_settled(host.io, os.getuid()) is (not refused and case != 'legacy-absent')
    assert inventory() == before, 'settlement observation must be read-only'
    if case in ('running', 'missing-expected', 'digest-drift', 'boot-same', 'boot-missing',
                'boot-malformed', 'boot-unreadable', 'boot-stored-missing', 'boot-stored-malformed'):
        with pytest.raises(refresh.RefreshRefused):
            refresh.refuse_unsettled(host.io)
        for method in ('Enable', 'Disable', 'IssueInvite', 'CancelInvite', 'RecoverInvite'):
            with pytest.raises(refresh.RefreshRefused):
                host.lifecycle.capture(method, os.getuid())
    if case in ('boot-committed', 'boot-rolled_back'):
        # Direct Disable after reboot need not invoke Refresh first.
        host.observers.close()
        expected = host.lifecycle.capture('Disable', os.getuid())
        assert host.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
        assert host.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected,
            revoke_succeeded=True) == {'outcome': 'off', 'residue': []}
        host.admin.users, host.admin.nodes = (), ()
        host.head.dial_ip = '192.168.1.42'
        assert host.lifecycle.dispatch('Enable', os.getuid(), 'enable',
            host.lifecycle.capture('Enable', os.getuid()), deadline=time.monotonic() + 480) == {
                'outcome': 'ready', 'residue': []}
        assert host.invites.dispatch('IssueInvite', os.getuid(), 'issue', host.invites.capture(os.getuid()),
            deadline=time.monotonic() + 60, before_commit=lambda: None)['result'] == 'complete'
    assert invoke() == {'outcome': 'refused' if refused else 'complete'}
    if refused:
        assert not marker.exists(), 'replacement ran without original-owner settlement'
        assert inventory() == before
    else:
        assert marker.read_text() == 'replacement dispatched'
        proof = refresh._holder_record(host.io)
        assert proof['state'] == 'settled' and proof['record'] == refresh._holder_digest(host.io)
        assert original is None or proof['owner'] != original['owner']
        assert not pending.exists()


@pytest.mark.parametrize('case', ['lost-reply', 'committed', 'running', 'missing',
    'digest-drift', 'corrupt', 'lock', 'expired', 'disconnect', 'bad-frame', 'read-error', 'slow-query',
    'owner-loss'])
def test_refresh_public_adopts_original_settlement(
        refresh_composition: Any, mount: Any, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    """Lost holder output permits only read-only slot retirement, then fresh auth.

    The real holder writes proof and loses its terminal frame. The real fixed
    child/transport reads it; no native effects are simulated by the observer.
    The existing native-holder table owns original descendant/Job settlement;
    these rows own live namespace sealing, read-only retry and nonblocking idle.
    Regression: release on absence/running/stale proof, omit delayed adoption,
    accept Boolean-like frames, or replay effects. No production test seam.
    """
    from runtime.remote_access import home_address_refresh as refresh, helper_generation as generation
    host, v = refresh_composition, mount
    if case == 'committed':
        assert host.refresh_call() == {'outcome': 'complete'}
        # Direct-owner fixture setup has no native producer; the subprocess
        # below must durably publish its OWN running/settled original proof.
        refresh._write_holder(host.io, dict(format='home-refresh-custody@1', owner='1' * 32,
            state='settled', record=refresh._holder_digest(host.io)), expected=None)
    source = Path(__file__).resolve().parents[1]
    script = f'''
import builtins,json,os,pathlib,sys
from types import SimpleNamespace
sys.path.insert(0,{str(source)!r})
from runtime.remote_access import home_activation_backend as backend
from runtime.remote_access.home_address_refresh import hold_refresh
from runtime.remote_access.installer import ManagedInstaller
root=pathlib.Path({str(host.root)!r})
def properties(name,keys):
    values=dict(LoadState='loaded',FragmentPath=str(root/'etc/systemd/system'/name),
        DropInPaths='',NeedDaemonReload='no',ActiveState='inactive',SubState='dead',
        Job='',MainPID='0',ControlPID='0',ControlGroup='')
    return {{k:values[k] for k in keys}}
io=ManagedInstaller(root=root,root_owner={(os.getuid(),os.getgid())!r},layout='deb',
    manager=SimpleNamespace(show_properties=properties),run=lambda *a,**kw:(1,'unavailable'))
request=json.loads(sys.stdin.buffer.readline())
if request['step']=='refresh':
    original=builtins.print
    def lost(*args,**kw):
        if args and '"result":"settled"' in str(args[0]): return
        original(*args,**kw)
    builtins.print=lost
    def dispatch():
        print('{{"outcome":"complete"}}',flush=True)
        return 0
    raise SystemExit(hold_refresh(io,request['deadline'],dispatch))
import io as streams
backend.ManagedInstaller=lambda **kw:io
backend.os.geteuid=lambda:0
sys.stdin=SimpleNamespace(buffer=streams.BytesIO(json.dumps(request).encode()))
raise SystemExit(backend.helper_main())
'''
    command = (sys.executable, '-I', '-c', script)
    monkeypatch.setattr(generation, 'LIFECYCLE_COMMAND', command)
    client = generation.HomeLifecycleClient('RefreshHomeAddress', 1000)
    if case == 'owner-loss':
        v.helper.audit.path = host.root / 'var/lib/happyranch-remote-access/fixture-audit.jsonl'
    client.activation = activation_tuple(host.root)
    v.reader.refresh_settlement = Mock(side_effect=client.refresh_settlement)
    v.message.get_member = lambda: 'RefreshHomeAddress'
    v.reader.refresh_address.side_effect = lambda expected, deadline, commit: v.h._helper_invite.effect(
        command, dict(method='RefreshHomeAddress', uid=1000, step='refresh', expected=expected,
                      deadline=time.monotonic() + 3), commit)
    v.admit()
    capture = v.helper.inflight
    assert capture is not None and v.helper.exit_requested and v.helper.name_owned
    assert v.helper.lifecycle_result == {'outcome': 'uncertain'}
    assert v.helper.refresh_recovery is v.helper.lifecycle_operation
    v.reader.refresh_settlement.assert_not_called()
    proof = host.path('/var/lib/happyranch-remote-access/home-refresh-custody.json')
    original = proof.read_bytes()
    value = json.loads(original)
    assert value['state'] == 'settled' and value['record'] == refresh._holder_digest(host.io)
    if case == 'running': proof.write_bytes(refresh._json(dict(value, state='running')))
    if case == 'missing': proof.unlink()
    if case == 'digest-drift': proof.write_bytes(refresh._json(dict(value, record='a' * 64)))
    if case == 'corrupt': proof.write_bytes(b'{bad proof')
    if case == 'expired': v.helper.clock = lambda: 1000.0
    if case == 'disconnect':
        v.helper._owner_changed(None, None, None, None, None, Variant('', (':1.42', ':1.42', '')), None)
        assert v.helper.cancelled
    if case in ('bad-frame', 'read-error'):
        monkeypatch.setattr(client, '_call', Mock(return_value={'settled': 1}) if case == 'bad-frame'
                            else Mock(side_effect=generation.GenerationUnavailable()))
    lock = os.open(proof.parent, os.O_RDONLY | os.O_DIRECTORY) if case == 'lock' else None
    if lock is not None: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if case == 'owner-loss':
        displaced = proof.parent.with_name('retained')
        proof.parent.rename(displaced)
        proof.parent.mkdir(mode=0o700)
        for path in displaced.iterdir():
            path.rename(proof.parent / path.name)
    audit, before = v.helper.audit.path.read_bytes(), staged_inventory(host.fixture)
    assert [json.loads(row)['stage'] for row in audit.splitlines()] == ['intent', 'uncertain']
    loop = SimpleNamespace(quit=Mock())
    blocked = case in ('running', 'missing', 'digest-drift', 'corrupt', 'lock', 'bad-frame', 'read-error')
    try:
        if case == 'slow-query':
            entered, gate = threading.Event(), threading.Event()
            def observe(remaining: float) -> bool:
                entered.set()
                assert gate.wait(3)
                return client.refresh_settlement(remaining)
            v.reader.refresh_settlement.side_effect = observe
            monkeypatch.setattr(v.h.threading, 'Thread', REAL_THREAD)
            started = time.monotonic()
            v.helper._idle(loop)
            worker = v.helper.refresh_observer
            try:
                assert time.monotonic() - started < .2 and entered.wait(1)
                assert v.helper.inflight is capture and not loop.quit.called
                v.helper._idle(loop)
                assert v.reader.refresh_settlement.call_count == 1, 'one observation worker at a time'
            finally:
                gate.set()
                worker.join(4)
            assert not worker.is_alive()
            v.helper._idle(loop)
        else:
            v.helper._idle(loop)
        assert staged_inventory(host.fixture) == before, 'observation wrote application or fence state'
        if case == 'owner-loss':
            assert v.helper.inflight is capture and not loop.quit.called
            assert any(os.path.samestat(path.stat(), displaced.stat())
                       for path in Path('/proc/self/fd').iterdir() if path.exists()), 'original inode unpinned'
            for path in proof.parent.iterdir():
                path.rename(displaced / path.name)
            proof.parent.rename(displaced.with_name('other'))
            displaced.rename(proof.parent)
            v.helper._idle(loop)
            assert v.helper.refresh_pin is None
        if blocked:
            assert v.helper.inflight is capture and not loop.quit.called and v.helper.name_owned
            assert v.helper.refresh_observer is None
            if lock is not None:
                os.close(lock)
                lock = None
            proof.write_bytes(original)
            proof.chmod(0o600)
            if case in ('bad-frame', 'read-error'): monkeypatch.delattr(client, '_call')
            repaired = staged_inventory(host.fixture)
            v.helper._idle(loop)
            assert staged_inventory(host.fixture) == repaired
        assert v.helper.inflight is None and v.helper.refresh_recovery is None
        assert v.helper.exit_requested and not v.helper.name_owned and loop.quit.called
        assert v.helper.lifecycle_result == {'outcome': 'uncertain'}
        assert v.helper.audit.path.read_bytes() == audit
        assert v.reader.refresh_address.call_count == 1 and v.helper.authority.call.call_count == 1
        v.helper._reply.assert_called_once_with(v.message, 'accepted')
    finally:
        if lock is not None: os.close(lock)


@pytest.mark.parametrize('cut', ['success', 'ordinary-error', 'producer-exit', 'lost-reply',
    'disconnect', 'cancel', 'deadline', 'uid-drift', 'audit-outcome', 'terminal-signal', 'lost-cancel-reply', 'preexisting-uncertain', 'member-exit', 'rollback-exit',
    'history-closed', 'history-rollback', 'history-rollback-closed', 'no-invite-history',
    'reboot-committed', 'reboot-nonterminal', 'reboot-rolled_back',
    'owner-intent', 'owner-child', 'owner-epoch', 'owner-outcome', 'owner-signal'])
def test_refresh_public_generation_recovery(refresh_composition: Any, mount: Any,
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cut: str) -> None:
    """R7-I/L/S: actual generation and original custody compose with fresh auth.

    The existing synthetic native seam persists its own loaded state across
    test-side forks. It never derives that state from a receipt or performs
    undo. Production transport/holder/transaction/private control/auth run.
    Observable: old/new complete generation, durable decision, unchanged stable
    authority, original slot settlement and freshly authorized recovery without
    committed-effect replay. Regression: resume forward from a partial journal,
    undo/replay a commit, or reuse authorization. Earlier holder/adoption tests
    use no-op producers; owner cuts bypass the mounted call. No production seam.
    """
    import signal
    from datetime import timedelta
    from runtime.remote_access import home_address_refresh as refresh, helper_invite, helper_control
    from runtime.remote_access.invite_v2 import decode
    from scripts.test_invite_control import Peer
    from runtime.remote_access.home_activation import HomeActivationStore
    from runtime.remote_access.service_manager import SystemdServiceManager
    no_invite = cut == 'no-invite-history'
    reboot = cut.startswith('reboot-')
    if reboot: cut = {'reboot-committed': 'success', 'reboot-nonterminal': 'producer-exit',
                      'reboot-rolled_back': 'ordinary-error'}[cut]
    if no_invite: cut = 'success'
    history_closed = cut in ('history-closed', 'history-rollback-closed')
    history_rollback = cut in ('history-rollback', 'history-rollback-closed')
    if history_rollback: cut = 'ordinary-error'
    elif history_closed: cut = 'success'
    host, v = refresh_composition, mount
    native_state, reached, diagnostic = (tmp_path / name for name in
        ('native-state.json', 'public-generation-cut', 'fork-diagnostic'))
    original_run, observe = host.io._run, host.loaded_observation
    native_pid = os.getpid()

    def save_native() -> None:
        loaded = {key: value.hex() if isinstance(value, bytes) else value
                  for key, value in host.loaded.items()}
        pending = native_state.with_suffix('.pending')
        pending.write_text(json.dumps(dict(states=host.states, calls=host.calls, loaded=loaded)))
        pending.replace(native_state)

    def load_native() -> None:
        state = json.loads(native_state.read_text())
        host.states.clear()
        host.states.update(state['states'])
        host.calls[:] = state['calls']
        host.loaded.clear()
        host.loaded.update({key: bytes.fromhex(value) if key in ('cert', 'key') else value
                            for key, value in state['loaded'].items()})

    def native(argv: list[str], **kw: Any) -> Any:
        load_native()
        result = original_run(argv, **kw)
        if argv[:2] == ['systemctl', 'show'] and result[0] == 0:
            # The observe socket belongs to the original simulated native
            # service, not to the subsequently forked helper client.
            result = (0, '\n'.join('MainPID=' + str(native_pid) if line.startswith('MainPID=')
                and line != 'MainPID=0' else line for line in result[1].splitlines()))
        if argv[0] == 'systemctl' and argv[1] != 'show': save_native()
        return result

    def observed() -> dict:
        load_native()
        return observe()

    save_native()
    host.io._run = native
    host.io.manager = SystemdServiceManager(system=True, run=native)
    host.loaded_observation = observed
    clock_offset = [0.0]
    v.helper.clock = lambda: time.monotonic() + clock_offset[0]
    v.helper.audit.path = host.root / 'var/lib/happyranch-remote-access/home-audit.jsonl'
    v.message.get_member = lambda: 'RefreshHomeAddress'
    v.message.get_serial = lambda: 17
    v.helper.connection.get_unique_name = lambda: ':1.100'
    v.helper.connection.emit_signal = Mock()
    v.reader.current_generation.side_effect = lambda remaining: backend.HelperLifecycleBackend(host.io).capture(
        'RefreshHomeAddress', os.getuid())
    v.reader.refresh_settlement = Mock(side_effect=lambda remaining:
        backend.HelperLifecycleBackend(host.io).dispatch('RefreshHomeAddress', os.getuid(),
            'settlement', None)['settled'])
    # Test-side fork replaces only exec at the existing Popen boundary so the
    # supported fixture's native and crypto seams survive in a separate process.
    # All framing, wait/kill, custody, descendants and live acknowledgements are
    # production code. No test implements an admission or settlement decision.
    phase, processes = ['first'], []
    render = refresh.HomeAddressRefresh._render
    check = refresh.HomeAddressRefresh._verify
    publish = refresh.HomeAddressRefresh._publish_member
    def rendering(self: Any) -> Any:
        result = render(self)
        if phase[0] == 'first' and cut in ('producer-exit', 'disconnect', 'cancel', 'deadline', 'uid-drift'):
            reached.write_text(cut)
            if cut == 'producer-exit': os._exit(23)
            self._live()
        return result
    def checking(self: Any, receipt: Any, *, old: bool) -> None:
        check(self, receipt, old=old)
        if (phase[0] == 'first' or history_rollback) and cut in ('ordinary-error', 'rollback-exit') and not old:
            if cut == 'ordinary-error': reached.write_text(cut)
            raise OSError('synthetic reached verification failure')
    def publishing(self: Any, path: str, *, new: bool) -> None:
        publish(self, path, new=new)
        if (phase[0] == 'first' and path == '/etc/happyranch/invite-issuer.json'
                and ((cut == 'member-exit' and new) or (cut == 'rollback-exit' and not new))):
            reached.write_text(cut)
            os._exit(23)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_publish_member', publishing)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_render', rendering)
    monkeypatch.setattr(refresh.HomeAddressRefresh, '_verify', checking)

    class ForkedChild:
        def __init__(self, command: Any, **kw: Any) -> None:
            assert command == ('fixture-refresh-holder',)
            if cut in ('owner-child', 'owner-epoch'):
                displace()
            assert kw == dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env={}, cwd='/')
            incoming, to_child = os.pipe()
            from_child, outgoing = os.pipe()
            sys.stdout.flush()
            self.pid, self.returncode = os.fork(), None
            if self.pid == 0:
                code = 1
                try:
                    os.close(to_child)
                    os.close(from_child)
                    sys.stdin = os.fdopen(incoming, 'r')
                    sys.stdout = os.fdopen(outgoing, 'w', buffering=1)
                    load_native()
                    # Holder observes the native owner's persisted state after
                    # its forked producer exits, independently of that producer.
                    original_print = __import__('builtins').print
                    if phase[0] == 'first' and cut == 'lost-reply':
                        def lost(*args: Any, **options: Any) -> None:
                            if args and '"result":"settled"' in str(args[0]):
                                reached.write_text(cut)
                                return
                            original_print(*args, **options)
                        __import__('builtins').print = lost
                    sys.argv = ['home_activation_backend.py']
                    backend.ManagedInstaller = lambda **kw: host.io
                    code = backend.helper_main()
                except BaseException as error:
                    diagnostic.write_text(type(error).__name__)
                os._exit(code)
            os.close(incoming)
            os.close(outgoing)
            self.stdin, self.stdout = os.fdopen(to_child, 'wb'), os.fdopen(from_child, 'rb')
            processes.append(self)
        def poll(self) -> int | None:
            if self.returncode is None:
                pid, status = os.waitpid(self.pid, os.WNOHANG)
                if pid: self.returncode = os.waitstatus_to_exitcode(status)
            return self.returncode
        def wait(self) -> int:
            if self.returncode is None:
                pid, status = os.waitpid(self.pid, 0)
                assert pid == self.pid
                self.returncode = os.waitstatus_to_exitcode(status)
            return self.returncode
        def terminate(self) -> None:
            if self.poll() is None: os.kill(self.pid, signal.SIGTERM)

    monkeypatch.setattr(helper_invite, 'subprocess', SimpleNamespace(**(dict(vars(subprocess)) | {'Popen': ForkedChild})))
    from runtime.remote_access import helper_generation
    monkeypatch.setattr(helper_generation, 'LIFECYCLE_COMMAND', ('fixture-refresh-holder',))
    def transport(expected: str, deadline: float, commit: Any) -> dict:
        def live() -> None:
            if phase[0] == 'first' and reached.exists():
                if cut == 'disconnect':
                    v.helper._owner_changed(None, None, None, None, None,
                        Variant('', (':1.42', ':1.42', '')), None)
                if cut == 'cancel': v.helper._cancel('unavailable')
                if cut == 'deadline': clock_offset[0] = deadline - time.monotonic() + 1
                if cut == 'uid-drift':
                    v.helper.connection.call_sync.return_value = Variant('', (os.getuid() + 1,))
            commit()
        assert deadline == v.helper.lifecycle_operation.budget.deadline
        client = helper_generation.HomeLifecycleClient('RefreshHomeAddress', os.getuid())
        client.activation = v.reader.activation
        return client.refresh_address(expected, deadline, live)
    v.reader.refresh_address.side_effect = transport
    # Real serving B10 owns trust changes across helper/producer replacement.
    now, control = host.invite_clock(), host.initial.control_plane_id
    host.manager.issue_invite_record(hashlib.sha256(b'synthetic-public-approved').hexdigest(),
                                    now + timedelta(seconds=240))
    approved = host.manager.redeem('synthetic-public-approved', 'approved-node', control, now)
    assert approved is not None
    assert host.manager.approve_pending(approved.generation, (control, 'approved-node')) is not None
    credential = host.manager.complete(approved.completion_handle, 'approved-node', control, now)
    assert credential is not None
    old_invite = None
    issuer_path = host.path('/var/lib/happyranch-remote-access/home-issuer/invite-issuer.json')
    issuer_before = None
    if not no_invite:
        issued = host.invites.dispatch('IssueInvite', os.getuid(), 'issue', host.invites.capture(os.getuid()),
            deadline=time.monotonic() + 60, before_commit=lambda: None)
        assert issued['result'] == 'complete'
        old_invite = decode(issued['invite'], now=int(now.timestamp()))
        assert old_invite.dial_ip == '192.168.1.40'
        issuer_before = json.loads(issuer_path.read_bytes())
    else:
        assert list(issuer_path.parent.iterdir()) == []
    if cut == 'preexisting-uncertain':
        issuer_before['outcome'] = 'uncertain'
        issuer_path.write_text(json.dumps(issuer_before))
    if cut == 'lost-cancel-reply':
        class LostReply(Peer):
            def sendall(self, raw: bytes) -> None:
                if (not reached.exists() and b'"result":"ok"' in raw and self.frames
                        and json.loads(self.frames[0])['method'] == 'invite-invalidate@1'):
                    self.frames.append(raw)
                    reached.write_text(cut)
                    raise OSError('synthetic lost B10 reply after serving commit')
                super().sendall(raw)
        handler = host.refresh_listener.handler
        monkeypatch.setattr(handler, 'handle', lambda connection:
            helper_control.ControlHandler.handle(handler, LostReply(connection, [])))
    stable_paths = ('/etc/happyranch/connector.json', '/etc/happyranch/control-ca.pem',
        '/var/lib/happyranch-tsnet-sidecar/credential.consumed',
        '/etc/happyranch/headscale/server.crt', '/etc/happyranch/headscale/server.key')
    stable = {path: host.path(path).read_bytes() for path in stable_paths}
    members = {path: host.path(path).read_bytes() for path in refresh.MEMBERS}
    trust = copy.deepcopy(host.trust.load())
    if cut.startswith('owner-'):
        from runtime.remote_access.source_record import Intent, STATE, MEMBERS
        state = host.root / STATE
        old = state.with_name('retained')
        audit = v.helper.audit
        retired = Intent(os.getuid(), '1'*32, 123, 321, 815, '2'*32, 1,
                         '3'*32, '4'*32, '5'*32, '6'*32, 'abandoned')
        for name, data in zip(MEMBERS, (retired.encode(), retired.anchor())):
            (state / name).write_bytes(data)
            (state / name).chmod(0o600)
        owner = v.helper._activation()
        deadlines = []
        commands = list(host.calls)

        def displace() -> None:
            assert v.helper.inflight is not None
            deadlines.append(v.helper.lifecycle_operation.budget.deadline)
            if cut == 'owner-epoch':
                from dataclasses import replace
                advanced = replace(retired, generation=2)
                for name, data in zip(MEMBERS, (advanced.encode(), advanced.anchor())):
                    (state / name).write_bytes(data)
                assert v.helper._activation() == (*owner[:2], 2)
                return
            state.rename(old)
            state.mkdir(mode=0o700)
            for path in old.iterdir():
                if path.name in MEMBERS:
                    (state / path.name).write_bytes(path.read_bytes())
                    (state / path.name).chmod(0o600)
                else:
                    path.rename(state / path.name)
            assert v.helper._activation() != owner and v.helper._activation()[-1] == owner[-1] == 1

        if cut not in ('owner-child', 'owner-epoch'):
            target, name = {'owner-intent': (v.helper, '_admit_intent'),
                            'owner-outcome': (audit, 'outcome'),
                            'owner-signal': (v.helper.connection, 'get_unique_name')}[cut]
            original = getattr(target, name)
            def after(*args: Any, **kwargs: Any) -> Any:
                value = original(*args, **kwargs)
                if not old.exists():
                    displace()
                return value
            monkeypatch.setattr(target, name, after)
    if cut == 'audit-outcome':
        outcome = v.helper.audit.outcome
        def failed_outcome(*args: Any, **kw: Any) -> None:
            reached.write_text(cut)
            raise OSError('synthetic audit outcome IO failure')
        monkeypatch.setattr(v.helper.audit, 'outcome', failed_outcome)
    if cut == 'terminal-signal':
        def lost_signal(*args: Any) -> None:
            reached.write_text(cut)
            raise OSError('synthetic terminal delivery loss')
        v.helper.connection.emit_signal.side_effect = lost_signal
    try:
        if cut == 'preexisting-uncertain':
            inventory, commands = staged_inventory(host.fixture), list(host.calls)
            # B16 now shares the actual activation directory. Advance the
            # expected log only for the two exact append operations. All
            # other writes, including writes between those appends, fail.
            log = str(v.helper.audit.path.relative_to(host.root))
            append, records = v.helper.audit.append, []
            def observe_append(record: Any) -> None:
                previous = inventory[log]
                assert staged_inventory(host.fixture)[log] == previous
                append(record)
                current = staged_inventory(host.fixture)[log]
                assert current[:6] == previous[:6]
                assert current[-1] == previous[-1] + v.h._home_audit.encode(record)
                inventory[log] = current
                records.append(record)
            monkeypatch.setattr(v.helper.audit, 'append', observe_append)
            v.admit()
            assert [(row.event.value, row.stage.value) for row in records] == [
                ('refresh', 'intent'), ('uncertain', 'uncertain')]
            assert records[0].intent_id == records[1].intent_id
            assert records[0].operation_id == records[1].operation_id
            assert v.helper.lifecycle_result == {'outcome': 'uncertain'}
            assert v.helper.inflight is None and refresh.original_settled(host.io, os.getuid())
            assert refresh.read_record(host.io) is None and host.fence.read() is None
            assert host.trust.load() == trust and json.loads(issuer_path.read_bytes()) == issuer_before
            after = staged_inventory(host.fixture)
            proof = 'var/lib/happyranch-remote-access/home-refresh-custody.json'
            assert after.pop(proof)[-1]
            parent = 'var/lib/happyranch-remote-access'
            assert after[parent][:6] == inventory[parent][:6]
            after[parent] = inventory[parent]
            assert after == inventory
            load_native()
            assert host.calls == commands
            return
        v.admit()
        assert not diagnostic.exists(), diagnostic.read_text() if diagnostic.exists() else ''
        if cut.startswith('owner-'):
            assert deadlines == [v.helper.lifecycle_operation.budget.deadline]
            assert all(process.poll() == 0 for process in processes)
            assert len(processes) == (0 if cut == 'owner-intent' else 1)
            assert v.helper.inflight is None and v.helper.refresh_recovery is None
            assert v.helper.lifecycle_result['outcome'] == ('refused' if cut == 'owner-intent' else 'uncertain')
            assert not v.helper.connection.emit_signal.called
            early = cut in ('owner-intent', 'owner-child', 'owner-epoch')
            if cut == 'owner-epoch':
                from dataclasses import replace
                retired = replace(retired, generation=2)
            for directory in ((state,) if cut == 'owner-epoch' else (state, old)):
                rows = [json.loads(line) for suffix in ('.1', '') if
                        (log := directory / (audit.path.name + suffix)).exists()
                        for line in log.read_bytes().splitlines()]
                stages = [row['stage'] for row in rows if row['event'] == 'refresh']
                assert stages == ([] if directory == old else ['intent'] if early else ['intent', 'outcome'])
                assert not any(row['stage'] == 'uncertain' for row in rows)
                assert (directory / MEMBERS[0]).read_bytes() == retired.encode()
                assert (directory / MEMBERS[1]).read_bytes() == retired.anchor()
            load_native()
            if early:
                assert refresh.read_record(host.io) is None and refresh._holder_record(host.io) is None
                assert host.calls == commands and host.fence.read() is None
                assert host.receipts.current() == host.initial
                assert {path: host.path(path).read_bytes() for path in members} == members
                assert json.loads(issuer_path.read_bytes()) == issuer_before and host.trust.load() == trust
            else:
                assert refresh.read_record(host.io)['phase'] == 'committed'
                assert host.receipts.current().dial_ip == '192.168.1.41'
                assert refresh.original_settled(host.io, os.getuid())
            return
        assert processes and all(process.poll() == 0 for process in processes)
        if cut != 'success': assert reached.read_text() == cut
        first = v.helper.lifecycle_result
        # C06: consume the exact (s) bytes from the production emitter, not a
        # hand-built terminal frame or a backend outcome dictionary.
        from importlib.util import spec_from_file_location, module_from_spec
        contract_path = Path(__file__).resolve().parents[1] / 'packaging/linux/desktop/connection_contract.py'
        contract_spec = spec_from_file_location('refresh_wire_contract', contract_path)
        native_contract = module_from_spec(contract_spec)
        contract_spec.loader.exec_module(native_contract)
        for emitted in v.helper.connection.emit_signal.call_args_list:
            wire = emitted.args[4].unpack()[0]
            parsed = native_contract.enable_terminal_frame(wire)
            assert parsed['method'] == 'RefreshHomeAddress'
            assert parsed['correlation'] == {'serial': 17, 'owner': ':1.100'}
            if first['outcome'] == 'rolled_back': assert parsed['category'] == 'rolled_back'
            for method in ('Enable', 'Disable', 'CancelInvite'):
                if parsed.get('category') == 'rolled_back':
                    with pytest.raises(ValueError):
                        native_contract.enable_terminal_frame(wire.replace('RefreshHomeAddress', method))
        if cut in ('success', 'ordinary-error', 'producer-exit'):
            assert v.helper.connection.emit_signal.called
        wire_target = os.environ.get('REFRESH_TERMINAL_TRACE')
        if wire_target and v.helper.connection.emit_signal.called:
            trace_path = Path(wire_target)
            frames = json.loads(trace_path.read_text()) if trace_path.exists() else []
            frames.extend(call.args[4].unpack()[0] for call in v.helper.connection.emit_signal.call_args_list)
            trace_path.write_text(json.dumps(frames) + '\n')
        record = refresh.read_record(host.io)
        committed = cut in ('success', 'lost-reply', 'audit-outcome', 'terminal-signal')
        terminal = committed or cut == 'ordinary-error'
        if terminal:
            assert record['phase'] == ('committed' if committed else 'rolled_back')
        else:
            assert record['phase'] in ('owned', 'publishing', 'rollback'), 'interrupted operation must remain preterminal'
        if cut in ('member-exit', 'rollback-exit'):
            issuer_ip = json.loads(host.path('/etc/happyranch/invite-issuer.json').read_bytes())['dial_ip']
            sidecar_ip = json.loads(host.path('/etc/happyranch/sidecar.json').read_bytes())['control_tls']['dial_ip']
            assert (issuer_ip, sidecar_ip) == (('192.168.1.41', '192.168.1.40') if cut == 'member-exit'
                                              else ('192.168.1.40', '192.168.1.41'))
        assert first == {'outcome': 'complete' if cut in ('success', 'terminal-signal') else
                         'rolled_back' if cut == 'ordinary-error' else 'uncertain'}
        assert host.fence.read()['state'] == ('open' if terminal else 'closed')
        if reboot:
            proof = host.path('/var/lib/happyranch-remote-access/home-refresh-custody.json')
            proof.write_bytes(refresh._json(dict(refresh._holder_record(host.io), state='running', record=None)))
            host.path('/proc/sys/kernel/random/boot_id').write_text('22222222-2222-4222-8222-222222222222\n')
        assert refresh.original_settled(host.io, os.getuid()), 'original holder must positively settle exact journal'
        if cut == 'lost-reply':
            assert v.helper.inflight is not None and v.helper.exit_requested
            loop = SimpleNamespace(quit=Mock())
            v.helper._idle(loop)
            assert v.helper.inflight is None and loop.quit.called and not v.helper.name_owned
            assert v.helper.lifecycle_result == first
        assert v.helper.inflight is None
        load_native()
        calls_before_retry = list(host.calls)
        original_id = record['operation_id']
        if cut == 'audit-outcome': monkeypatch.setattr(v.helper.audit, 'outcome', outcome)
        v.helper.connection.emit_signal.side_effect = None
        clock_offset[0] = 0.0
        v.helper.connection.call_sync.return_value = Variant('', (os.getuid(),))
        phase[0] = 'recovery'
        # A replacement namespace must authenticate even with a positive original
        # receipt. Denial has zero effect, then a distinct fresh check may recover.
        v.renew()
        before_denial = staged_inventory(host.fixture)
        v.helper._dispatch(v.message)
        capture = v.helper.inflight
        assert capture is not None
        v.helper._authorized(v.helper.authority, Variant('', ((False, False, {}),)), capture)
        assert v.helper.inflight is None
        assert staged_inventory(host.fixture) == before_denial
        load_native()
        assert host.calls == calls_before_retry
        v.renew()
        host.receipts = HomeActivationStore(root=host.root, root_owner=host.io.root_owner)
        host.lifecycle = backend.HelperLifecycleBackend(host.io)
        v.admit()
        assert v.helper.authority.call.call_count == 3
        assert all(call.args[0] == 'CheckAuthorization' for call in v.helper.authority.call.call_args_list)
        assert v.helper.lifecycle_result == {'outcome': 'complete' if terminal and not history_rollback else 'rolled_back'}
        assert v.helper.inflight is None and refresh.original_settled(host.io, os.getuid())
        final = refresh.read_record(host.io)
        if cut != 'ordinary-error': assert final['operation_id'] == original_id
        load_native()
        if committed: assert host.calls == calls_before_retry, 'committed retry replayed native effects'
        address = '192.168.1.41' if terminal and not history_rollback else '192.168.1.40'
        receipt = host.receipts.current()
        assert receipt.dial_ip == address and receipt.activation_generation == (1 if terminal and not history_rollback else 0)
        assert host.loaded['headscale']['listen_addr'] == address + ':28443'
        assert host.loaded['sidecar']['control_tls']['dial_ip'] == address
        assert json.loads(host.path('/etc/happyranch/invite-issuer.json').read_bytes())['dial_ip'] == address
        assert host.fence.read()['state'] == 'open'
        assert {path: host.path(path).read_bytes() for path in stable_paths} == stable
        after = host.trust.load()
        for field in ('connector_identity', 'pairing_epoch', 'revocation_epoch', 'devices',
                      'current_device_id', 'pending_pairings'):
            assert getattr(after, field) == getattr(trust, field)
        assert after.invite_record is after.pending_approval is after.delivery is None
        if old_invite is not None:
            assert host.manager.redeem(old_invite.pair_secret, 'old-node', control, now) is None
        assert host.manager.admit(credential, 'approved-node', control, now).ok
        if no_invite:
            assert sorted(p.name for p in issuer_path.parent.iterdir()) in ([], ['invite-issuer.lock'])
        else:
            assert json.loads(issuer_path.read_bytes()) == issuer_before | {'outcome': 'recovered'}
        assert not host.renewals and len(host.mints) == 1
        if not terminal: assert {path: host.path(path).read_bytes() for path in refresh.MEMBERS} == members
        for path, digest in receipt.member_digests.items():
            assert hashlib.sha256(host.path(path).read_bytes()).hexdigest() == digest
        assert v.helper._reply.call_count == 2 and v.helper._error.call_count == 1
        assert {path: host.path(path).read_bytes() for path in host.native_authority} == host.native_authority
        if cut == 'success' or history_rollback:
            # R7-D6: the real original holder has settled. Same-generation
            # republish and the existing Disable path must understand retained
            # refresh records without acquiring authority from them.
            retained = {path: host.path(path).read_bytes() for path in (
                refresh.PATH, '/' + refresh.DIRECTORY + '/home-refresh-custody.json',
                '/etc/happyranch/home-refresh/admission.json', '/etc/happyranch/home-refresh.required')}
            before_republish = staged_inventory(host.fixture)
            from runtime.remote_access.home_activation import HomeActivationError
            with pytest.raises(HomeActivationError):
                host.io.publish_home_units()
            assert staged_inventory(host.fixture) == before_republish
            assert host.io.inventory().state == 'owned-activated', 'valid terminal refresh fence rejected by inventory'
            before_inventory_calls = list(host.calls)
            for invalid in ('unknown-child', 'wrong-operation', 'missing-original-records'):
                fence_path = host.path('/etc/happyranch/home-refresh/admission.json')
                extra = fence_path.with_name('foreign')
                moved = []
                try:
                    if invalid == 'unknown-child':
                        extra.write_bytes(b'synthetic unowned fence child')
                        extra.chmod(0o600)
                    elif invalid == 'wrong-operation':
                        changed = json.loads(retained['/etc/happyranch/home-refresh/admission.json'])
                        changed['operation_id'] = 'f' * 32
                        fence_path.write_text(json.dumps(changed))
                    else:
                        for path in (refresh.PATH, '/' + refresh.DIRECTORY + '/home-refresh-custody.json'):
                            original = host.path(path)
                            saved = tmp_path / ('test-owned-' + original.name)
                            original.rename(saved)
                            moved.append((original, saved))
                    assert host.io.inventory().state == 'manual-install-conflict', invalid
                    assert host.calls == before_inventory_calls, 'invalid fence inventory caused native effects'
                finally:
                    if invalid == 'unknown-child':
                        extra.unlink(missing_ok=True)
                    elif invalid == 'wrong-operation':
                        fence_path.write_bytes(retained['/etc/happyranch/home-refresh/admission.json'])
                    for original, saved in moved:
                        saved.rename(original)
            host.observers.close()
            expected = host.lifecycle.capture('Disable', os.getuid())
            stopped = host.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)
            assert stopped['outcome'] == 'in_progress', stopped
            cleaned = host.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected, revoke_succeeded=True)
            assert cleaned == {'outcome': 'off', 'residue': []}
            assert host.receipts.current() is None and host.transactions.read_optional() is None
            assert not host.path('/var/lib/happyranch-headscale/db.sqlite').exists()
            assert not host.path('/var/lib/happyranch-tsnet-sidecar/tailscaled.state').exists()
            assert {path: host.path(path).read_bytes() for path in retained} == retained
            assert json.loads(host.lifecycle.capture('Enable', os.getuid()))['prestate'] == 'post-disable'
            before_republish = staged_inventory(host.fixture)
            host.io.publish_home_units()
            assert staged_inventory(host.fixture) == before_republish
            host.admin.users, host.admin.nodes = (), ()
            host.head.dial_ip = '192.168.1.42'
            enabled = host.lifecycle.dispatch('Enable', os.getuid(), 'enable',
                host.lifecycle.capture('Enable', os.getuid()), deadline=time.monotonic() + 480)
            assert enabled == {'outcome': 'ready', 'residue': []}
            current = host.receipts.current()
            assert current.phase == 'ready' and current.operation_id != receipt.operation_id
            assert current.dial_ip == '192.168.1.42'
            assert {path: host.path(path).read_bytes() for path in retained} == retained
            from runtime.remote_access.helper_invite_backend import HelperInviteBackend
            invites = HelperInviteBackend(host.io)
            result = invites.dispatch('IssueInvite', os.getuid(), 'issue', invites.capture(os.getuid()),
                deadline=time.monotonic() + 60, before_commit=lambda: None)
            assert result['result'] == 'complete', 'historical refresh lineage blocked current issuance'
            details = decode(result['invite'], now=int(host.invite_clock().timestamp()))
            assert details.dial_ip == current.dial_ip and hashlib.sha256(details.ca_der).hexdigest() == current.ca_der_sha256
            assert host.manager.redeem(details.pair_secret, 'new-node', control, host.invite_clock()) is not None
            if history_closed:
                from runtime.remote_access import home_refresh_fence
                # Damage after Enable: clean Disable/Enable itself requires OPEN.
                home_refresh_fence.publish(host.io, operation_id=final['operation_id'],
                    generation=receipt.activation_generation, state='closed')
                assert host.io.inventory().state == 'manual-install-conflict'
            before_unchanged, calls = staged_inventory(host.fixture), list(host.calls)
            with pytest.raises(refresh.RefreshRefused):
                host.lifecycle.capture('RefreshHomeAddress', os.getuid())
            assert staged_inventory(host.fixture) == before_unchanged and host.calls == calls
            host.head.dial_ip = '192.168.1.41'
            history_rollback = False  # The next activation's fresh operation may commit.
            begin = refresh.HomeAddressRefresh._begin
            intent_observation = tmp_path / 'new-activation-refresh-intent.json'
            def beginning(self: Any, uid: int, expected: str) -> None:
                begin(self, uid, expected)
                intent = refresh.read_record(host.io)
                intent_observation.write_text(json.dumps(dict(inherited_issuer=intent['issuer'] is not None,
                    new_operation=intent['operation_id'] != final['operation_id'])))
            monkeypatch.setattr(refresh.HomeAddressRefresh, '_begin', beginning)
            v.renew()
            v.admit()
            assert v.helper.lifecycle_result == {'outcome': 'complete'}, 'historical terminal record vetoed the current activation'
            assert json.loads(intent_observation.read_text()) == dict(inherited_issuer=False, new_operation=True)
            assert v.helper.inflight is None and refresh.original_settled(host.io, os.getuid())
            fresh = host.receipts.current()
            assert fresh.dial_ip == '192.168.1.41' and fresh.activation_generation == current.activation_generation + 1
            assert fresh.operation_id == current.operation_id and fresh.home_endpoint == current.home_endpoint
            assert fresh.ca_der_sha256 == current.ca_der_sha256
            assert refresh.read_record(host.io)['operation_id'] != final['operation_id']
            assert host.manager.redeem(details.pair_secret, 'late-node', control, host.invite_clock()) is None
    finally:
        for process in processes:
            if process.poll() is None: process.terminate()
            process.wait()


@pytest.mark.parametrize('outcome', ['refused', 'uncertain'])
def test_issue_invite_competing_writer(mount: Any, tmp_path: Path, outcome: str,
                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """The child must be able to take the real lock, then settle while a new writer holds it."""
    v = mount
    state = tmp_path / 'var/lib/happyranch-remote-access'
    state.mkdir(mode=0o700, parents=True)
    for parent in (tmp_path / 'var', tmp_path / 'var/lib'):
        parent.chmod(0o755)
    io = backend.ManagedInstaller(root=tmp_path, root_owner=(os.getuid(), os.getgid()))
    v.helper.audit.path = state / 'home-audit.jsonl'
    v.message.get_member = lambda: 'IssueInvite'
    synced = []
    fsync = os.fsync

    def observe(fd: int) -> None:
        if stat.S_ISREG(os.fstat(fd).st_mode):
            probe = os.open(v.helper.audit.path, os.O_RDONLY)
            try:
                assert os.path.samestat(os.fstat(fd), os.fstat(probe))
                with pytest.raises(BlockingIOError):
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                synced.append(json.loads(v.helper.audit.path.read_text().splitlines()[-1])['stage'])
            finally:
                os.close(probe)
        fsync(fd)

    monkeypatch.setattr(os, 'fsync', observe)
    entered, finish = threading.Event(), threading.Event()
    clock = [100.]
    v.helper.clock = lambda: clock[0]

    def child(expected: str, deadline: float, commit: Any) -> dict:
        assert deadline == 220 and v.helper.inflight
        with io._release_operation():
            assert json.loads(v.helper.audit.path.read_text())['stage'] == 'intent'
            commit()
        entered.set()
        assert finish.wait(3)
        if outcome == 'uncertain':
            raise OSError('synthetic lost reply')
        return {'result': 'refused'}

    v.reader.issue_invite = Mock(side_effect=child)
    worker = REAL_THREAD(target=v.admit)
    worker.start()
    try:
        assert entered.wait(3)
        with io._release_operation():
            clock[0] = 219.
            finish.set()
            worker.join(.75)
            assert not worker.is_alive(), 'reply blocked by competing installer'
            rows = list(map(json.loads, v.helper.audit.path.read_text().splitlines()))
            assert [r['stage'] for r in rows] == ['intent', 'outcome' if outcome == 'refused' else 'uncertain']
            assert synced == [r['stage'] for r in rows]
            assert rows[0]['event'] == 'invite_issued' and rows[1]['outcome'] == outcome
            assert rows[0]['intent_id'] == rows[1]['intent_id']
            assert rows[0]['operation_id'] == rows[1]['operation_id']
            assert v.helper.inflight is None and v.helper.lifecycle_result['outcome'] == outcome
            v.helper._error.assert_called_once_with(v.message, 'unavailable' if outcome == 'refused' else outcome)
            assert not v.helper._reply.called and not v.effects
            assert 'synthetic lost reply' not in v.helper.audit.path.read_text()
            assert {p.name for p in state.iterdir()} == {'home-audit.jsonl'}
    finally:
        finish.set()
        worker.join(3)
    assert not worker.is_alive()


@pytest.mark.parametrize('cut', ['stable', 'rotate', 'pread', 'fsync', 'rotate-loss', 'reply', 'log'])
def test_issue_invite_settlement_custody(issue_mount: Any, tmp_path: Path, cut: str,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    from runtime.remote_access.source_record import STATE
    v = issue_mount
    state = tmp_path / STATE
    old = state.with_name('retired')
    log = v.helper.audit.path = state / 'home-audit.jsonl'
    backup = log.with_suffix('.jsonl.1')
    owner = v.helper._activation()
    reached = []
    deadlines = []
    attempts = []

    def observe(*args: Any) -> None:
        attempts.append((v.helper.inflight is not None, v.helper.lifecycle_operation.budget.deadline))

    v.helper._error.side_effect = v.sent.side_effect = observe
    intent = v.helper.audit.intent
    def admitted(*args: Any, **kwargs: Any) -> Any:
        record = intent(*args, **kwargs)
        deadlines.append(v.helper.lifecycle_operation.budget.deadline)
        if cut in ('rotate', 'rotate-loss'):
            # Fill the current generation after intent, leaving the row last.
            data = log.read_bytes()
            log.write_bytes(b'\n' * ((1 << 20) - len(data)) + data)
        return record

    def stages(path: Path) -> list[str]:
        return [json.loads(line)['stage'] for line in path.read_bytes().splitlines() if line]

    def displace() -> None:
        assert v.journal.exists() and not reached
        reached.append(cut)
        if cut == 'log':
            log.rename(state / 'previous')
            log.write_bytes((state / 'previous').read_bytes())
        else:
            state.rename(old)
            state.mkdir(mode=0o700)
            (old / 'home-issuer').rename(state / 'home-issuer')
            log.write_bytes((old / log.name).read_bytes().lstrip().splitlines()[0] + b'\n')
        log.chmod(0o600)

    def current(fd: int) -> bool:
        return not reached and v.journal.exists() and log.exists() and os.path.samestat(log.stat(), os.fstat(fd))

    pread, fsync = os.pread, os.fsync
    def tail(fd: int, size: int, offset: int) -> bytes:
        result = pread(fd, size, offset)
        if cut in ('pread', 'rotate-loss', 'log') and current(fd):
            displace()
        return result

    def sync(fd: int) -> None:
        fsync(fd)
        if cut == 'fsync' and current(fd) and stages(log) == ['intent', 'outcome']:
            displace()

    validate = v.h._helper_invite.validate_issued
    def validated(frame: dict) -> Any:
        value = validate(frame)
        if cut == 'reply' and not reached and stages(log) == ['intent', 'outcome']:
            displace()
        return value

    monkeypatch.setattr(v.helper.audit, 'intent', admitted)
    monkeypatch.setattr(v.h._helper_invite, 'validate_issued', validated)
    monkeypatch.setattr(os, 'pread', tail)
    monkeypatch.setattr(os, 'fsync', sync)
    v.admit()
    assert v.record()['outcome'] == 'issued' and v.control.reserve_invite.call_count == 2
    assert attempts == [(True, deadlines[0])] and v.helper.inflight is None
    assert deadlines == [v.reader.issue_invite.call_args.args[1]]
    if cut in ('stable', 'rotate'):
        assert not reached and not v.helper._error.called and v.sent.call_count == 1
        assert v.helper.lifecycle_result['outcome'] == 'complete'
        if cut == 'rotate':
            assert stages(backup) == ['intent'] and stages(log) == ['outcome']
        else:
            assert stages(log) == ['intent', 'outcome']
        return
    assert reached == [cut]
    assert not v.sent.called and v.helper.lifecycle_result['outcome'] == 'uncertain'
    v.helper._error.assert_called_once_with(v.message, 'uncertain')
    if cut == 'log':
        assert stages(state / 'previous') == ['intent']
        assert stages(log) == ['intent']
    else:
        assert v.helper._activation() != owner and stages(log) == ['intent']
        assert stages(old / log.name) == (['intent', 'outcome'] if cut in ('fsync', 'reply') else ['intent'])
        assert not (old / backup.name).exists()


@pytest.mark.parametrize('method', ['Enable', 'ReplaceFailed', 'Disable', 'RetryPolicyRenewal',
                                    'CancelInvite', 'RecoverInvite', 'IssueInvite'])
def test_lifecycle_displaced_after_intent(mount: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                         method: str) -> None:
    v = mount
    state, retained = tmp_path / 'activation', tmp_path / 'retained'
    state.mkdir(mode=0o700)
    v.helper.audit.path = state / 'home-audit.jsonl'
    v.message.get_member = lambda: method
    v.message.get_serial = lambda: 17
    v.helper.connection.get_unique_name = lambda: ':1.100'
    v.helper.connection.emit_signal = Mock()
    v.reader.retry_policy = Mock(return_value={'outcome': 'complete'})
    v.reader.recover_invite = Mock(return_value={'outcome': 'complete', 'invite': 'none', 'cleanup': 'not_needed'})
    v.reader.issue_invite = Mock(return_value={'result': 'refused'})
    admitted = v.helper._admit_intent

    def move(*args: Any, **kw: Any) -> Any:
        record = admitted(*args, **kw)
        state.rename(retained)
        state.mkdir(mode=0o700)
        return record

    monkeypatch.setattr(v.helper, '_admit_intent', move)
    v.admit()
    assert not v.effects and not v.helper.control.revoke_all.called
    for effect in (v.reader.effect, v.reader.retry_policy, v.reader.recover_invite, v.reader.issue_invite):
        effect.assert_not_called()
    assert not list(state.iterdir()) and v.helper.inflight is None
    assert [json.loads(row)['stage'] for row in (retained / 'home-audit.jsonl').read_bytes().splitlines()] == ['intent']
    assert not v.helper.connection.emit_signal.called
    if method == 'IssueInvite':
        assert not v.helper._reply.called and v.helper._error.call_count == 1


def _admitted_invite(v: Any, method: str = 'IssueInvite') -> Any:
    """Bind the existing in-process child double like helper_main. Keep both histories."""
    from dataclasses import replace
    from runtime.remote_access import helper_generation, source_record as sr

    h = v.helper
    v.message.get_member = lambda: method
    state = v.journal.parent.parent
    prior = state.with_name('prior')
    h.audit.path = state / 'home-audit.jsonl'
    retired = sr.Intent(os.getuid(), '1'*32, 123, 321, 815, '2'*32, 1, '3'*32, '4'*32, '5'*32, '6'*32, 'abandoned')

    def pair(intent: sr.Intent) -> None:
        for name, data in zip(sr.MEMBERS, (intent.encode(), intent.anchor())):
            (state / name).write_bytes(data)
            (state / name).chmod(0o600)

    pair(retired)
    owner = h._activation()
    admission = SimpleNamespace(owner=owner, prior=prior, state=state)
    client = helper_generation.HomeLifecycleClient(method, 1000)
    step = 'issue' if method == 'IssueInvite' else 'recover'
    transport = v.reader.issue_invite if step == 'issue' else v.reader.recover_invite
    dispatch = transport.side_effect

    def admitted(expected: str, deadline: float, commit: Any) -> dict:
        admission.slot, admission.deadline = h.inflight, deadline
        client.activation = v.reader.activation
        assert client.activation == owner and admission.slot.activation == owner
        request = dict(step=step, expected=client._bound(expected))
        with sr._admitted_operation(request):
            return dispatch(request['expected'], deadline, commit)

    def displace(cut: str) -> None:
        assert h.inflight is admission.slot and h._activation() == owner
        if cut == 'epoch':
            pair(replace(retired, generation=2))
            assert h._activation() == (*owner[:2], 2)
            return
        state.rename(prior)
        state.mkdir(mode=0o700)
        pair(retired)
        for path in prior.iterdir():
            if path.name in sr.MEMBERS:
                continue
            if cut == 'fresh' and path.name == 'home-issuer':
                v.journal.parent.mkdir(mode=0o700)
                assert not path.samefile(v.journal.parent)
            else:
                path.rename(state / path.name)
        assert h._activation() != owner and h._activation()[2] == owner[2]

    def history() -> list[dict]:
        def rows(base: Path) -> list[dict]:
            return [json.loads(line) for suffix in ('.1', '') if (p := base / (h.audit.path.name + suffix)).exists()
                    for line in p.read_bytes().splitlines()]
        current = rows(state)
        assert not rows(prior)
        assert len({(r['operation_id'], r['intent_id']) for r in current}) == 1
        event = {'IssueInvite': 'invite_issued', 'CancelInvite': 'invite_cancelled', 'RecoverInvite': 'invite_recovered'}
        assert all(r['event'] == ('uncertain' if r['stage'] == 'uncertain' else event[method]) for r in current)
        return current

    transport.side_effect = admitted
    admission.displace, admission.history = displace, history
    return admission


@pytest.mark.parametrize('cut', ['stable', 'inode', 'epoch', 'deadline', 'cancel', 'slot', 'expiry',
                                 'caller', 'caller-read', 'generation', 'construction', 'transport'])
def test_issue_invite_native_dispatch(issue_mount: Any, monkeypatch: pytest.MonkeyPatch, cut: str,
                                      caplog: Any, capsys: Any) -> None:
    v = issue_mount
    h = v.helper
    a = _admitted_invite(v)
    clock, lag = h.clock, [0.]
    h.clock = lambda: clock() + lag[0]
    successor = object()
    attempts = []
    reached = []
    journal = []

    class Reply:
        def set_body(self, variant: Variant) -> None:
            frame = json.loads(variant.unpack()[0])
            assert set(frame) == {'result', 'invite', 'expires_at'} and frame['result'] == 'complete'
            assert v.record()['outcome'] == 'issued' and v.record()['expires_at'] == frame['expires_at']
            assert [row['stage'] for row in a.history()] == ['intent', 'outcome']
            journal.append(v.journal.read_bytes())
            reached.append(cut)
            if cut in ('inode', 'epoch'):
                a.displace(cut)
            if cut == 'deadline':
                lag[0] = 121
            if cut == 'expiry':
                expires = frame['expires_at']
                monkeypatch.setattr(time, 'time', lambda: expires)
            if cut == 'cancel':
                h._cancel('disconnected')
            if cut == 'slot':
                h.inflight = successor
            if cut == 'caller':
                h.connection.call_sync.return_value = Variant('', (1001,))
            if cut == 'caller-read':
                generation = v.reader.current_generation.side_effect

                def changed(*args: Any) -> str:
                    value = generation(*args)
                    h.connection.call_sync.return_value = Variant('', (1001,))
                    return value

                v.reader.current_generation.side_effect = changed
            if cut == 'generation':
                v.token['operation'] = 'f' * 32
            if cut == 'construction':
                raise OSError('synthetic construction failure')

    def send(reply: Any, flags: int) -> None:
        attempts.append(('invite' if isinstance(reply, Reply) else reply, h._activation() == a.owner,
                         h.inflight is a.slot, h.clock() < a.deadline, time.time() < v.record()['expires_at']))
        if cut == 'transport':
            raise OSError('synthetic transport loss')

    v.h.Gio.DBusSendMessageFlags = SimpleNamespace(NONE=0)
    v.message.new_method_reply = Reply
    v.message.new_method_error_literal = lambda name, category: category
    h.connection.send_message = send
    h._error = type(h)._error.__get__(h)
    v.admit()
    assert reached == [cut] and journal == [v.journal.read_bytes()]
    assert h.lifecycle_operation.budget.deadline == a.deadline
    assert attempts == [('invite' if cut in ('stable', 'transport') else 'uncertain',
                         cut not in ('inode', 'epoch'), cut != 'slot', cut != 'deadline', cut != 'expiry')]
    assert h.inflight is (successor if cut == 'slot' else None)
    rows = a.history()
    assert rows[1]['outcome'] == 'succeeded'
    assert [r['stage'] for r in rows] == (['intent', 'outcome'] if cut in ('stable', 'inode', 'epoch')
                                          else ['intent', 'outcome', 'uncertain'])
    assert h.lifecycle_result['outcome'] == ('complete' if cut == 'stable' else 'uncertain')
    assert h.invite_observation[2]['invite'] == ('issued' if cut == 'stable' else 'uncertain')
    retained = repr((rows, journal, h.lifecycle_result, h.invite_observation)) + caplog.text + ''.join(capsys.readouterr())
    assert 'hrinvite2:' not in retained


@pytest.mark.parametrize('cut', ['stable', 'unrelated', 'body', 'loss', 'foreign', 'transport', 'successor'])
def test_issue_invite_caller_loss(issue_mount: Any, monkeypatch: pytest.MonkeyPatch, cut: str,
                                  caplog: Any, capsys: Any) -> None:
    """Race the subscribing context against the accepted worker on separate threads."""
    from dataclasses import replace
    from runtime.remote_access.invite_v2 import decode

    v = issue_mount
    h, a = v.helper, _admitted_invite(v)
    sr = v.h._source_record
    sender = ':1.43' if cut == 'unrelated' else ':1.42'
    h.cursors = {sender: 'cursor', ':1.44': 'other'}
    waiting = threading.Event()
    workers, attempts, steps, journal = [], [], [], []
    mutation = h.lock

    class ObservedLock:
        # Keep the real RLock. Resume the read only when the signal has
        # unpacked the loss and reached the contended cursor cleanup.
        acquire, release = mutation.acquire, mutation.release

        def __enter__(self) -> None:
            if threading.current_thread() is signal and not waiting.is_set():
                if mutation.acquire(blocking=False):
                    mutation.release()
                    raise AssertionError('worker did not hold the mutation lock')
                waiting.set()
            assert mutation.acquire(timeout=5)

        def __exit__(self, *args: Any) -> None:
            mutation.release()

    signal = REAL_THREAD(target=h._owner_changed, daemon=True, args=(
        None, 'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
        'NameOwnerChanged', Variant('(sss)', (sender, sender, '')), None))
    h.lock = ObservedLock()

    def lose_sender() -> None:
        if sender == a.slot.sender:
            h.connection.call_sync.side_effect = OSError('sender gone')
        signal.start()
        assert waiting.wait(5)
        steps.append('loss')

    def worker(**kwargs: Any) -> threading.Thread:
        workers.append(REAL_THREAD(**kwargs))
        return workers[-1]

    def uid(*args: Any) -> Variant:
        if journal:
            assert args[3] == 'GetConnectionUnixUser' and args[4].unpack() == (a.slot.sender,)
            steps.append('uid')
        return Variant('(u)', (1000,))

    read = sr._read

    def observe(directory: int, owner: tuple, name: str) -> bytes | None:
        data = read(directory, owner, name)
        if steps == ['body', 'uid', 'uid'] and name == sr.NAME:
            assert data and os.fstat(directory).st_ino == a.owner[1]
            steps.append('intent')
            if cut in ('loss', 'foreign', 'unrelated'):
                lose_sender()
                if cut == 'foreign':
                    a.displace('inode')
        elif name == sr.ANCHOR and 'intent' in steps and 'anchor' not in steps:
            assert data
            steps.append('anchor')
        return data

    class Reply:
        def set_body(self, variant: Variant) -> None:
            frame = json.loads(variant.unpack()[0])
            assert set(frame) == {'result', 'invite', 'expires_at'} and frame['result'] == 'complete'
            self.frame = frame
            assert v.record()['outcome'] == 'issued' and v.record()['expires_at'] == frame['expires_at']
            journal.append(v.journal.read_bytes())
            steps.append('body')
            if cut == 'body':
                lose_sender()

    def send(reply: Any, flags: int) -> None:
        steps.append('attempt')
        attempts.append(('invite' if isinstance(reply, Reply) else reply, h.inflight is a.slot,
                         h._activation() == a.owner, h.clock() < a.deadline, time.time() < v.record()['expires_at']))
        if isinstance(reply, Reply):
            decoded = decode(reply.frame['invite'], now=int(time.time()))
            assert decoded.expires_at == reply.frame['expires_at']
        if cut in ('transport', 'successor'):
            lose_sender()
            if cut == 'successor':
                h.inflight = a.successor = replace(a.slot)
            raise OSError('synthetic lost transport')

    monkeypatch.setattr(v.h.threading, 'Thread', worker)
    monkeypatch.setattr(sr, '_read', observe)
    h.connection.call_sync.side_effect = uid
    h.connection.send_message = send
    h._error = type(h)._error.__get__(h)
    v.message.new_method_reply = Reply
    v.message.new_method_error_literal = lambda name, category: (name, category)
    v.admit()
    assert len(workers) == 1
    workers[0].join(10)
    assert not workers[0].is_alive()
    if cut != 'stable':
        assert signal.ident is not None
        signal.join(5)
        assert not signal.is_alive() and h.cursors == {':1.44': 'other'}
    early = cut in ('loss', 'foreign', 'unrelated')
    late = cut in ('transport', 'successor')
    if cut == 'body':
        assert steps == ['body', 'loss', 'attempt']
    else:
        assert steps == (['body', 'uid', 'uid', 'intent'] + ['loss'] * early
                         + ['anchor', 'attempt'] + ['loss'] * late)
    closed = ('ai.happyranch.RemoteAccess1.Error.uncertain', 'uncertain')
    assert attempts == [(closed if cut in ('body', 'loss', 'foreign') else 'invite', True, cut != 'foreign', True, True)]
    assert h.inflight is (a.successor if cut == 'successor' else None)
    if cut in ('stable', 'unrelated', 'successor'):
        assert not h.cancelled
    assert h.lifecycle_operation.budget.deadline == a.deadline
    assert journal == [v.journal.read_bytes()] and v.record()['outcome'] == 'issued'
    assert v.control.reserve_invite.call_count == 2 and sum(e[0] == 'create' for e in v.events) == 1
    rows = a.history()
    success = cut in ('stable', 'unrelated')
    assert rows[1]['outcome'] == 'succeeded'
    assert [r['stage'] for r in rows] == (['intent', 'outcome'] if success or cut == 'foreign'
                                          else ['intent', 'outcome', 'uncertain'])
    assert h.lifecycle_result['outcome'] == ('complete' if success else 'uncertain')
    observed = SimpleNamespace(generation=7, operation='b' * 32, release_uid=1000)
    invite, _ = h._invite_status(1000, observed, time.monotonic() + 2)
    assert invite.state.value == ('issued' if success else 'uncertain')
    assert invite.deadline_utc_seconds == (v.record()['expires_at'] if success else None)
    retained = repr((attempts, rows, journal, h.lifecycle_result, h.invite_observation, invite))
    assert 'hrinvite2:' not in retained + caplog.text + ''.join(capsys.readouterr())


@pytest.mark.parametrize('cut', ['stable', 'lineage', 'fresh', 'epoch', 'open', 'read', 'timeout', 'pending',
                                 'sync', 'issued', 'published', 'uncertain', 'recovery'])
def test_issue_invite_issuer_custody(issue_mount: Any, monkeypatch: pytest.MonkeyPatch, cut: str) -> None:
    from runtime.remote_access import invite_issuer as core
    v = issue_mount
    h = v.helper
    a = _admitted_invite(v)
    reached, writes = [], []
    directory = v.journal.parent
    original = directory.stat()
    pending = directory / 'invite-issuer.pending'
    lineage, acquire, read = v.child._lineage, core._directory, core.HomeInviteIssuer._read
    reserve = v.control.reserve_invite.side_effect
    opened, sync, publish = os.open, os.fsync, os.replace

    def intervene() -> None:
        a.displace(cut)
        reached.append(cut)

    def after_lineage() -> Any:
        value = lineage()
        if cut in ('lineage', 'fresh', 'epoch'):
            intervene()
        return value

    @contextmanager
    def after_open(path: Path) -> Any:
        with acquire(path) as parent:
            if cut == 'open' and not reached:
                intervene()
            yield parent

    def after_read(*args: Any) -> Any:
        value = read(*args)
        if not reached and (cut == 'read' or (cut == 'recovery' and value is not None)):
            intervene()
        if cut == 'timeout' and not reached:
            from runtime.remote_access import invite_recovery
            monkeypatch.setattr(invite_recovery, 'time', SimpleNamespace(monotonic=lambda: a.deadline))
            h.lifecycle_operation.budget.clock = lambda: a.deadline
            reached.append(cut)
        return value

    def creating(name: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        fd = opened(name, flags, *args, **kwargs)
        if flags & os.O_CREAT and name in ('invite-issuer.pending', 'invite-issuer.lock'):
            writes.append((name, h._activation() == a.owner and not (cut == 'timeout' and reached)))
            if cut == 'pending' and name == pending.name and not reached:
                intervene()
        return fd

    def synced(fd: int) -> None:
        sync(fd)
        if os.path.samestat(os.fstat(fd), original):
            writes.append(('directory sync', h._activation() == a.owner))
        if pending.exists() and os.path.samestat(os.fstat(fd), pending.stat()) and not reached:
            if cut == 'sync' or (cut == 'issued' and v.journal.exists()):
                intervene()

    def renamed(name: str, *args: Any, **kwargs: Any) -> None:
        if name == pending.name:
            writes.append((v.journal.name, h._activation() == a.owner and not (cut == 'timeout' and reached)))
        publish(name, *args, **kwargs)
        if cut == 'published' and name == pending.name and v.record()['outcome'] == 'issued':
            intervene()

    def reserved(*args: Any) -> int:
        result = reserve(*args)
        if cut in ('uncertain', 'recovery') and v.control.reserve_invite.call_count == 2:
            if cut == 'uncertain':
                intervene()
            raise OSError('synthetic lost reservation')
        return result

    monkeypatch.setattr(v.child, '_lineage', after_lineage)
    monkeypatch.setattr(core, '_directory', after_open)
    monkeypatch.setattr(core.HomeInviteIssuer, '_read', after_read)
    monkeypatch.setattr(os, 'open', creating)
    monkeypatch.setattr(os, 'fsync', synced)
    monkeypatch.setattr(os, 'replace', renamed)
    v.control.reserve_invite.side_effect = reserved
    v.admit()
    assert reached == ([] if cut == 'stable' else [cut])
    assert os.path.samestat(original, ((a.prior / directory.name) if cut == 'fresh' else directory).stat())
    assert not (a.prior / directory.name).exists() or not list((a.prior / directory.name).iterdir())
    assert all(current for _, current in writes), writes
    early = cut in ('lineage', 'fresh', 'epoch', 'open')
    names = [] if early else ['invite-issuer.lock']
    if cut in ('pending', 'sync', 'issued'):
        names.append(pending.name)
        assert (pending.stat().st_size == 0 if cut == 'pending' else
                json.loads(pending.read_bytes())['outcome'] == ('issued' if cut == 'issued' else 'minting'))
    late = cut in ('stable', 'issued', 'published', 'uncertain', 'recovery')
    if late:
        names.append(v.journal.name)
        assert v.record()['outcome'] == ('issued' if cut in ('stable', 'published') else 'minting')
    assert sorted(p.name for p in directory.iterdir()) == sorted(names)
    assert v.control.reserve_invite.call_count == (2 if late else 0)
    assert len([e for e in v.events if e[0] == 'create']) == int(late)
    assert late or not v.events
    assert h.inflight is None
    assert (v.sent.call_count, h._error.call_count) == ((1, 0) if cut == 'stable' else (0, 1))
    assert h.lifecycle_result['outcome'] == ('complete' if cut == 'stable' else 'uncertain')
    stages = ['intent', 'outcome'] if cut == 'stable' else ['intent']
    assert [r['stage'] for r in a.history()] == (['intent', 'uncertain'] if cut == 'timeout' else stages)


@pytest.mark.parametrize('method', ['CancelInvite', 'RecoverInvite'])
@pytest.mark.parametrize('cut', ['lineage', 'first', 'final'])
def test_recovery_issuer_custody(invite_mount: Any, monkeypatch: pytest.MonkeyPatch,
                                 method: str, cut: str) -> None:
    v = invite_mount
    a = _admitted_invite(v, method)
    journal = v.record()
    lineage, sync = v.child._lineage, os.fsync
    pending = v.journal.with_suffix('.pending')
    reached = []

    def after_lineage() -> Any:
        value = lineage()
        if cut == 'lineage':
            (v.journal.parent / 'invite-issuer.lock').unlink()
            a.displace('fresh')
            reached.append(cut)
        return value

    def synced(fd: int) -> None:
        sync(fd)
        if not reached and pending.exists() and os.path.samestat(os.fstat(fd), pending.stat()):
            phase = json.loads(pending.read_bytes())['outcome']
            if (cut, phase) in (('first', 'uncertain'), ('final', 'recovered')):
                a.displace(cut)
                reached.append(cut)

    monkeypatch.setattr(v.child, '_lineage', after_lineage)
    monkeypatch.setattr(os, 'fsync', synced)
    v.admit()
    assert reached == [cut]
    if cut == 'lineage':
        assert not list(v.journal.parent.iterdir())
        previous = a.prior / 'home-issuer' / v.journal.name
        assert json.loads(previous.read_bytes()) == journal
    else:
        assert v.record() == journal | {'outcome': 'uncertain' if cut == 'final' else 'issued'}
        assert json.loads(pending.read_bytes()) == journal | {'outcome': 'recovered' if cut == 'final' else 'uncertain'}
    assert bool(v.control.calls) == bool(v.events) == (cut == 'final')
    assert (v.trust.load().invite_record is None) == (cut == 'final')
    assert len(v.original.calls) == 1 and v.helper.inflight is None
    assert v.helper.lifecycle_result['outcome'] == 'uncertain'
    assert [r['stage'] for r in a.history()] == ['intent']
