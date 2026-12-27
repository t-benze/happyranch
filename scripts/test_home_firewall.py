"""F3 checks in the existing temp-root/fake-native activation venue.

Run: PYTHONPATH=$PWD uv run --frozen --python /usr/bin/python3 pytest scripts/test_home_firewall.py -q --tb=short

Four answers (no test-only production seams in any case):
* test_lifecycle_rules [none/untagged/deny/log/owned/inactive]: observable CLI argv, real
  journal/audit bytes, unchanged repeated Enable and Turn off rule preservation;
  regression = ignore a UFW match collision, repeat settled intents, or delete
  by ports alone. The inactive row retains ownership after UFW is disabled so
  Turn off removes the persisted rules. F2 tests inspect only advice;
  existing B6 tests never simulate UFW. The worker uses the distro UFWRule
  matcher; the fake native CLI refuses any colliding add independently.
* test_interrupted_add [resume/cleanup], test_interrupted_helper_enable,
  test_failed_enable_rolls_back [journal_commit/native_add]: durable
  intent precedes native add; a fresh owner adopts/removes the tagged rule
  after reply loss. Regression = commit ownership only after add or erase the
  plan on failure, or trust CLI add success without readback. The native_add
  row observes refusal and rollback when no rule appeared despite exit zero;
  the journal_commit row covers a later persistence failure. B4 crash tests
  have no external firewall state.
* test_no_firewall_effect [absent/inactive], test_rejected_subnet [wide/public/
  missing/ambiguous]: observable no native command and named journal/Status
  skip. Regression = ignore activity/private-prefix constraints. Selector tests
  do not own firewall effects. test_kernel_prefix additionally observes the
  production netlink decoder, a distinct wire-decoding risk.
* test_legacy_journal: exact old byte roundtrip and recovery transition retaining
  the optional record; regression = require the new field or drop ownership
  during B7. B4 tests predate F3.
* test_status_ports: public V2 roundtrip and native host projection; regression
  = discard/reject the per-port extension. F2 cases carry only aggregate advice.
* test_status_journal_without_ufw [firewall/status]: backend Status returns the recorded per-port
  effect without a live UFW worker, retaining journal/audit bytes. Regression =
  reintroduce the extra UFW read and lose recorded facts on its timeout. The
  projection-only test above does not exercise the backend or its read budget.
  The status case also exercises the fixed child-response decoder.
  No production seam; the existing native fixture owns activation effects.
* test_refused_enable_keeps_rules [unauthenticated/already_ready]: observable
  rules/journal unchanged on backend admission refusal; regression = run cleanup
  before activation admission from an unguarded exception
  handler. Existing auth tests have no firewall side effect to protect.
* test_worker_cli_identity: worker constructs the distro frontend with the real
  CLI path, so UFW's security checks can stat it, and returns one JSON document
  when the real distro formatter emits success messages. Regression = leave
  Python -c argv until mutation or import UFW before redirecting its bound
  stdout. The former fake CLI never emitted the real formatter's output.
  The test observes lifecycle READY and both recorded rules; no production seam.
  The shared NativeUFW fixture also checks the fixed subprocess PATH in
  test_worker_cli_identity, test_lock_unavailable, test_owned_lock_unavailable,
  test_lifecycle_rules, test_interrupted_add, test_failed_enable_rolls_back,
  test_interrupted_helper_enable and test_refused_enable_keeps_rules. Dropping
  PATH breaks real UFW's sysctl lookup; the F2 advice fixture covers a separate
  subprocess boundary and never starts this worker. No production seam added.
* test_lock_unavailable [missing/readonly, active/unverified]: real worker lock-open failure yields
  durable per-port skip, public Status, unchanged rules and successful Turn off;
  next Enable can acquire rules after access returns. Regression = allow UFW
  to create a missing lock or treat EROFS as activation failure. Existing
  absent/inactive rows do not execute the worker or model sandbox lock access.
* test_owned_lock_unavailable: retained ownership refuses successful cleanup
  when the lock becomes unavailable, with durable per-port remove intent also
  reported by journal-only Status. Regression =
  classify every lock failure as a skip. Inactive row retains a usable lock.
  An extra live Status read would hide the recorded cleanup intent; the ready
  Status case does not exercise this uncertain-cleanup state.
* test_packaged_lock_mount: externally consumed systemd shape grants precisely
  the optional UFW lock while retaining hardening. Regression = omit the file
  grant or replace it with a directory. Existing unit cases cover state dirs.
* NativeUFW users above construct rules with the distro CLI parser, retaining
  its persisted hex comments. Literal-comment specs must fail adoption/removal;
  the old direct UFWRule fixture masked that shipping representation boundary.
* test_unowned_rules_survive_turn_off [tcp/udp/both/foreign-udp]: identical
  untagged rules on either/both ports and the retained foreign-comment UDP case
  survive public Turn off with every rule field unchanged and no duplicate add.
  Regression = port-only/comment-only cleanup or refusing cleanup merely
  because an unowned rule exists. The lifecycle collision table
  covers one TCP collision at a time, not both pre-existing unowned ports.
* test_surviving_delete [none/foreign/deny/log]: after CLI delete success without
  removal, journal and Status retain remove_intent and audit stays uncertain,
  even when another collision masks the tagged rule in aggregate state.
  Regression = trust CLI success or only collision-prioritized readback.
  Existing lifecycle tests assume deletion succeeds; lock failure is earlier.
  Both new cases use test-side native effects only, with no production seam.
* test_ready_refresh_keeps_firewall_journal: legacy READY refresh adds both
  rules without reminting or changing the READY receipt; a fresh backend reads
  both port facts from the joined journal. Regression = drop the READY-path
  firewall reconciliation. The normal fresh-activation cases do not start with
  a legacy READY/journal pair. This rejects receipt-field-loss as an explanation
  of JOB-9838; it does not reproduce that job's public Status transport failure.
* test_live_status_after_restart [none/deleted/manual/deny/inactive/unavailable]:
  a fresh backend compares persisted settled effects with live native UFW,
  reports absent/unknown rules as unverified and manual rules as unowned, and
  changes no journal/audit/rules/commands. Regression = report the old journal
  as current live evidence. The journal-budget and pure projection cases never
  change live UFW after activation. No production seam.
* test_interrupted_helper_enable now covers both add replies and the boundary
  after both adds but before READY, each followed by Enable or Turn off. The
  public result and rule projection prove recovery without duplicates/orphans,
  preserving the unrelated rule and existing Ruling 7/B7 sequence. Regression =
  omit exception/Turn off firewall cleanup. Earlier first-add-only coverage
  did not reach either later boundary. Faults remain in the existing fixture.

TASK-19599 authoring answers (all use existing venues, no production test seam):
* test_interrupted_no_effect_cleanup [pending/absent/inactive/lock-unavailable]:
  observable = persisted first cleanup write, then fresh-owner cleanup twice
  and Enable while UFW is absent. Regression = replace no-effect provenance
  with native remove_intent. test_no_firewall_effect never interrupted cleanup;
  test_owned_lock_unavailable instead owns genuinely uncertain removal.
* test_worker_lifetime [ufw/refresh, helper-timeout/native-timeout/successful-reply]:
  observable = no late effect after original custody becomes available, strict
  success only after descendant reaping, and bounded cleanup of real processes.
  Regression = kill only the backend/worker or release custody before reaping.
  Existing Crash fixtures have no surviving OS processes. The harmless worker
  body is substituted only in the test's backend process; launcher, supervisor,
  descriptor inheritance, group signaling and helper transport remain real.
  Refresh uses its real native command worker and substituted harmless executable,
  covering the separate materializer transport and larger bounded reply. Neither
  owner proves the mounted refresh helper slot or PID-1 job settlement.
* test_worker_deadline_after_lock: observable = activation refusal, no native
  rule command and no acquired rule after the existing lock consumes the worker
  budget. Regression = omit the worker's post-lock absolute deadline check.
  Distinct risk from lifetime tests: a still-live worker may otherwise reset or
  ignore its deadline before an effect. Existing fixtures never advance that
  clock across lock acquisition. Clock/lock substitutions are test-side only.
* test_worker_posix_readback_lock: observable = a separate process cannot acquire
  the private native lock during fresh rule matching and activation reaches
  READY. Regression = omit re-acquisition after the distro CLI releases its
  nested lockf handle. NativeUFW's older boolean lock cannot observe POSIX
  process-wide unlock semantics. Real distro locking plus the separate probe
  owns that gap; all rule effects remain synthetic.
NativeUFW's Popen adapter preserves its worker/CLI assertions and supports the
old launcher for fail-before execution; no existing assertion is weakened.
TASK-20339 custody extraction fixture reconciliation: test_worker_cli_identity
and the existing NativeUFW consumers now bind the full fixed supervisor argv,
including its 1024-byte UFW cap and installed helper_custody.py sibling. A changed
cap or sibling path must fail before the fixture models native rule effects.
The independent rule/audit/lock assertions remain; native lifetime tests own
real holder execution. This is a test-side ABI adapter, no production seam.
"""
from __future__ import annotations

import builtins
import contextlib
import ctypes
import errno
import fcntl
import importlib.util
import io
import json
import os
import runpy
import stat
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from runtime.remote_access import home_firewall as f, host_firewall, status_v2
from runtime.remote_access.home_activation_backend import HomeActivationBackend
from runtime.remote_access.home_audit import AUDIT_PATH
from runtime.remote_access.home_activation_coordinator import ActivationRefused
from runtime.remote_access.home_activation_txn import HomeActivationTransaction, validate_transaction_transition
from runtime.remote_access.home_firewall_record import COMMENT, PORTS, FirewallRecord
from runtime.remote_access.home_headscale import LANDefaultRoute, LANInterface
from scripts.test_home_activation_backend import composition  # noqa: F401
from scripts.test_home_activation_txn import Crash, Venue, venue  # noqa: F401


class NativeUFW:
    """Execute the shipped worker with distro matching and fake OS/CLI effects."""
    def __init__(self, v: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.syspath_prepend('/usr/lib/python3/dist-packages')
        monkeypatch.setattr(builtins, '_', lambda value: value, raising=False)
        from ufw.common import UFWRule
        from ufw.parser import UFWCommandRule
        from ufw.util import hex_encode
        from runtime.remote_access import home_activation_backend
        monkeypatch.setattr(home_activation_backend, 'inspect_ufw', lambda **kw: 'clear')
        self.Rule = UFWRule
        self.CommandRule, self.hex_encode = UFWCommandRule, hex_encode
        self.v, self.rules, self.commands = v, [], []
        self.bindings = {('192.168.1.0/24', '192.168.1.40')}
        self.active, self.locked, self.crash_after_add = True, False, False
        self.crash_port = None
        self.lock_error = None
        self.distro_messages = False
        self.keep_deleted_rule = False
        self.discard_added_rule = False
        self.worker_outputs = []
        self.frontend_argv = []
        self.lock_opens = []
        monkeypatch.setattr(f, 'host_firewall', SimpleNamespace(observe_ufw=lambda **kw:
            host_firewall.UFWObservation('clear', 'active' if self.active else 'inactive')))
        monkeypatch.setattr(f.subprocess, 'run', self.run)
        monkeypatch.setattr(f.subprocess, 'Popen', self.popen)

    def rule(self, port: int, proto: str, *, comment: str = COMMENT, action: str = 'allow',
             subnet: str = '192.168.1.0/24', address: str = '192.168.1.40', log: bool = False) -> Any:
        args = [action] + (['log'] if log else []) + [
            'proto', proto, 'from', subnet, 'to', address, 'port', str(port)]
        if comment:
            args += ['comment', comment]
        return self.CommandRule(action).parse(args).data['rule']

    def lock(self, path: str) -> object:
        assert path == '/run/ufw.lock' and not self.locked
        self.locked = True
        return object()

    def unlock(self, lock: object) -> None:
        assert self.locked
        self.locked = False

    def cli(self, path: str, run_name: str) -> None:
        assert path == '/usr/sbin/ufw' and run_name == '__main__' and self.locked
        args = self.worker_sys.argv
        remove = args[1] == 'delete'
        spec = args[2:] if remove else args[1:]
        assert spec[0:2] == ['allow', 'proto'] and spec[3] == 'from' and spec[5] == 'to'
        assert spec[7] == 'port' and spec[9:] == ['comment', COMMENT]
        port, proto = int(spec[8]), spec[2]
        assert (port, proto) in PORTS and (spec[4], spec[6]) in self.bindings
        index = PORTS.index((port, proto))
        refresh = self.v.path('/var/lib/happyranch-remote-access/home-refresh-txn.json')
        if refresh.exists():
            # Independent native boundary: the refresh owner must persist its
            # exact old/new intent before the real worker reaches UFW's CLI.
            current = json.loads(refresh.read_bytes())
            from runtime.remote_access.home_activation import ACTIVATION_PATH, HomeActivationReceipt
            import base64
            old = HomeActivationReceipt.parse(base64.b64decode(current['members'][ACTIVATION_PATH]['old']))
            bindings = {(current['firewall']['old']['subnet'], old.dial_ip),
                        (current['firewall']['new']['subnet'], current['selection']['address'])}
            assert (spec[4], spec[6]) in bindings
            key = 'removed' if (spec[4], spec[6]) == (current['firewall']['old']['subnet'], old.dial_ip) else 'added'
            assert current['firewall'][key][index] is True
        else:
            txn = self.v.transactions.read_optional()
            assert txn.firewall.states[index] == ('remove_intent' if remove else 'add_intent')
        audit = json.loads(self.v.path('/var/lib/happyranch-remote-access/home-audit.jsonl').read_text().splitlines()[-1])
        assert audit['stage'] == 'intent' and audit['subject_id'] == 'subject-home-firewall-' + proto
        if refresh.exists():
            assert audit['event'] == 'refresh'
        rule = self.rule(port, proto, subnet=spec[4], address=spec[6])
        self.commands.append(tuple(args))
        if remove:
            assert any(self.Rule.match(old, rule) == 0 for old in self.rules)
            if not self.keep_deleted_rule:
                self.rules[:] = [old for old in self.rules if self.Rule.match(old, rule) != 0]
        else:
            assert all(self.Rule.match(old, rule) == 1 for old in self.rules), 'CLI would rewrite an existing rule'
            if not self.discard_added_rule:
                self.rules.append(rule)
            if self.crash_after_add or self.crash_port == port:
                self.crash_after_add = False
                self.crash_port = None
                raise Crash()
        if self.distro_messages:
            self.worker_util.msg('Rule deleted' if remove else 'Rule added')
        raise SystemExit(0)

    def popen(self, argv: tuple, **kwargs: Any) -> Any:
        native = self
        class Child:
            returncode = 0
            finished = False
            output = b''
            def communicate(self, data: bytes | None = None, timeout: float | None = None) -> tuple:
                if not self.finished:
                    self.finished = True
                    self.output = native.run(argv, input=data, **kwargs).stdout
                return self.output, None
            def terminate(self) -> None:
                self.finished, self.returncode = True, -15
        return Child()

    def run(self, argv: tuple, **kwargs: Any) -> Any:
        assert argv == ('/usr/bin/python3', '-I', '-c', f._WORKER) or argv == (
            '/usr/bin/python3', '-I', '-c', f._SUPERVISOR, f._WORKER, str(os.getpid()),
            '1024', str(Path(__file__).resolve().parents[1] / 'runtime/remote_access/helper_custody.py'))
        assert kwargs['cwd'] == '/' and kwargs['env'] == {'LC_ALL': 'C', 'LANG': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'}
        self.worker_sys = SimpleNamespace(stdin=io.StringIO(kwargs['input'].decode()), argv=['-c'])
        ui = SimpleNamespace(get_status=lambda: 'Status: active' if self.active else 'Status: inactive',
            backend=SimpleNamespace(get_rules_ipv4=lambda: self.rules, get_rules_ipv6=lambda: []))
        def frontend(dryrun: bool) -> Any:
            self.frontend_argv.append(list(self.worker_sys.argv))
            return ui
        def open_lock(path: str, flags: int) -> int:
            assert path == '/run/ufw.lock' and not flags & os.O_CREAT
            self.lock_opens.append(path)
            if self.lock_error is not None:
                raise OSError(self.lock_error, 'synthetic lock unavailable', path)
            return -1
        state = '/var/lib/happyranch-remote-access'
        def fixed_script(path: str, **kwargs: Any) -> Any:
            if path == '/usr/sbin/ufw':
                return self.cli(path, **kwargs)
            assert Path(path) == Path(f.__file__).with_name('source_record.py')
            return runpy.run_path(path)

        def worker_open(path: str, flags: int) -> int:
            return os.open(self.v.path(path), flags) if path == state else open_lock(path, flags)

        modules = {'sys': self.worker_sys,
            'ufw.common': SimpleNamespace(UFWRule=self.Rule),
            'ufw.frontend': SimpleNamespace(UFWFrontend=frontend),
            'ufw.util': SimpleNamespace(create_lock=self.lock, release_lock=self.unlock,
                                       hex_encode=self.hex_encode),
            'os': SimpleNamespace(stat=lambda path, **kw: os.stat(self.v.path(path), **kw) if path == state
                else SimpleNamespace(st_mode=stat.S_IFREG, st_size=100),
                open=worker_open, close=lambda fd: None if fd == -1 else os.close(fd),
                fstat=lambda fd: SimpleNamespace(st_mode=stat.S_IFREG, st_uid=0) if fd == -1 else os.fstat(fd),
                O_DIRECTORY=os.O_DIRECTORY,
                O_WRONLY=os.O_WRONLY, O_NOFOLLOW=os.O_NOFOLLOW, O_CLOEXEC=os.O_CLOEXEC,
                O_NONBLOCK=os.O_NONBLOCK),
            'runpy': SimpleNamespace(run_path=fixed_script),
            'gettext': SimpleNamespace(install=lambda domain: None)}
        importing = builtins.__import__
        def isolated_import(name: str, *args: Any, **kw: Any) -> Any:
            if name == 'ufw.util' and self.distro_messages:
                # Fresh process semantics: msg's output default is bound when
                # the worker imports the real distro formatter, not by pytest.
                from ufw import util
                spec = importlib.util.spec_from_file_location('f3_distro_util', util.__file__)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                module.create_lock, module.release_lock = self.lock, self.unlock
                self.worker_util = module
                return module
            return modules[name] if name in modules else importing(name, *args, **kw)
        buffer = io.BytesIO()
        output = io.TextIOWrapper(buffer, encoding='utf-8')
        with contextlib.redirect_stdout(output):
            try:
                exec(f._WORKER, {'__builtins__': {**vars(builtins), '__import__': isolated_import}})
            except SystemExit as result:
                assert result.code in (None, 0)
        output.flush()
        wire = buffer.getvalue()
        self.worker_outputs.append(wire)
        return SimpleNamespace(returncode=0, stdout=wire)


def start(v: Any) -> None:
    expected = v.lifecycle.capture('Enable', os.getuid())
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'enable', expected,
                               deadline=time.monotonic() + 480)['outcome'] == 'ready'


def test_worker_cli_identity(composition: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    native = NativeUFW(composition, monkeypatch)
    native.distro_messages = True
    try:
        start(composition)
        assert composition.transactions.read_optional().firewall.states == ('added', 'added')
        composition.observers.close()
        expected = composition.lifecycle.capture('Disable', os.getuid())
        composition.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)
        assert composition.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected,
            revoke_succeeded=True)['outcome'] == 'off'
    finally:
        # Inspect the worker's actual output even when the lifecycle has
        # already rolled its failed add back and refused READY.
        for wire in native.worker_outputs:
            assert type(json.loads(wire)) is dict
    assert native.frontend_argv and all(args == ['/usr/sbin/ufw'] for args in native.frontend_argv)
    assert native.rules == [] and len(native.commands) == 4


@pytest.mark.parametrize('lock_error', [errno.ENOENT, errno.EROFS], ids=['missing', 'readonly'])
@pytest.mark.parametrize('availability', ['active', 'unverified'])
def test_lock_unavailable(composition: Any, monkeypatch: pytest.MonkeyPatch, lock_error: int,
                          availability: str) -> None:
    v = composition
    native = NativeUFW(v, monkeypatch)
    native.lock_error = lock_error
    # A missing lock makes even UFW's read-only status command fail in the
    # packaged namespace. Do not rely on an active observation to handle it.
    native_observer = f.host_firewall.observe_ufw
    monkeypatch.setattr(f.host_firewall, 'observe_ufw', lambda **kw:
        host_firewall.UFWObservation('unverified', availability))
    unrelated = native.rule(22, 'tcp', comment='unrelated')
    native.rules.append(unrelated)
    start(v)
    assert native.rules == [unrelated] and native.commands == []
    assert native.lock_opens and native.frontend_argv == []
    assert v.transactions.read_optional().firewall.states == ('skipped_ufw_lock_unavailable',) * 2
    assert set(v.lifecycle.dispatch('Enable', os.getuid(), 'firewall', None)['ports'].values()) == {
        'skipped_ufw_lock_unavailable'}
    before = v.transactions.read_optional().to_bytes(), v.path(str(AUDIT_PATH)).read_bytes()
    start(v)
    assert (v.transactions.read_optional().to_bytes(), v.path(str(AUDIT_PATH)).read_bytes()) == before
    v.observers.close()
    expected = v.lifecycle.capture('Disable', os.getuid())
    v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected, revoke_succeeded=True)['outcome'] == 'off'
    assert native.rules == [unrelated] and native.commands == []
    native.lock_error = None
    monkeypatch.setattr(f.host_firewall, 'observe_ufw', native_observer)
    start(v)
    assert v.transactions.read_optional().firewall.states == ('added',) * 2
    assert len(native.commands) == 2


def test_owned_lock_unavailable(composition: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = composition
    native = NativeUFW(v, monkeypatch)
    start(v)
    before = [dict(rule.__dict__) for rule in native.rules]
    native.lock_error = errno.EROFS
    owner = f.HomeLANFirewall(v.transactions)
    with pytest.raises(ValueError):
        owner.cleanup()
    assert [rule.__dict__ for rule in native.rules] == before
    assert v.transactions.read_optional().firewall.states == ('remove_intent', 'added')
    assert owner.status(timeout=1) == {'28443/tcp': 'remove_intent', '23478/udp': 'added'}


def test_packaged_lock_mount() -> None:
    unit = (Path(__file__).parents[1] / 'packaging/linux/systemd/happyranch-remote-access-helper.service').read_text()
    entries = [line.partition('=')[2] for line in unit.splitlines() if line.startswith('ReadWritePaths=')]
    assert '-/run/ufw.lock' in entries
    assert all(path.lstrip('-') not in ('/run', '/var/run', '/run/') for entry in entries for path in entry.split())
    for directive in ('ProtectSystem=strict', 'ProtectHome=read-only', 'PrivateTmp=yes',
                      'NoNewPrivileges=yes', 'User=root'):
        assert directive in unit.splitlines()


@pytest.mark.parametrize('collision', ['none', 'untagged', 'deny', 'log', 'owned', 'inactive'])
def test_lifecycle_rules(composition: Any, monkeypatch: pytest.MonkeyPatch, collision: str) -> None:
    v = composition
    native = NativeUFW(v, monkeypatch)
    unrelated = native.rule(22, 'tcp', comment='founder unrelated', subnet='10.10.0.0/24')
    native.rules.append(unrelated)
    existing = None
    if collision not in ('none', 'inactive'):
        existing = native.rule(28443, 'tcp', comment=COMMENT if collision == 'owned' else '',
            action='deny' if collision == 'deny' else 'allow', log=collision == 'log')
        native.rules.append(existing)
    snapshot = [dict(rule.__dict__) for rule in native.rules]
    start(v)
    expected = ('preexisting_not_owned' if collision == 'untagged' else
                'blocked_by_existing' if collision in ('deny', 'log') else 'added')
    assert v.transactions.read_optional().firewall.states == (expected, 'added')
    assert [args[args.index('port') + 1] for args in native.commands] == (
        ['28443', '23478'] if collision in ('none', 'inactive') else ['23478'])
    ports = v.lifecycle.dispatch('Enable', os.getuid(), 'firewall', None)['ports']
    assert ports == {'28443/tcp': expected, '23478/udp': 'added'}
    journal = v.transactions.read_optional().to_bytes()
    audit = v.path(str(AUDIT_PATH)).read_bytes()
    commands = list(native.commands)
    start(v)
    assert v.transactions.read_optional().to_bytes() == journal
    assert v.path(str(AUDIT_PATH)).read_bytes() == audit
    assert native.commands == commands
    if collision == 'inactive':
        native.active = False
        start(v)
        assert v.transactions.read_optional().to_bytes() == journal
        assert v.path(str(AUDIT_PATH)).read_bytes() == audit and native.commands == commands
        # Live advice no longer claims active rules. Durable acquisition still
        # owns the exact persisted-rule cleanup below.
        assert v.lifecycle.dispatch('Enable', os.getuid(), 'firewall', None)['ports'] == {
            '28443/tcp': 'unverified', '23478/udp': 'unverified'}
    v.observers.close()
    captured = v.lifecycle.capture('Disable', os.getuid())
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', captured)['outcome'] == 'in_progress'
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', captured, revoke_succeeded=True)['outcome'] == 'off'
    preserved = snapshot[:1] if collision == 'owned' else snapshot
    assert [rule.__dict__ for rule in native.rules] == preserved
    assert all(args[1] in ('allow', 'delete') for args in native.commands)


@pytest.mark.parametrize('manual_ports,udp_comment', [((0,), ''), ((1,), ''), ((0, 1), ''),
    ((0, 1), 'founder LAN rule')], ids=['tcp', 'udp', 'both', 'foreign-udp'])
def test_unowned_rules_survive_turn_off(composition: Any, monkeypatch: pytest.MonkeyPatch,
                                      manual_ports: tuple[int, ...], udp_comment: str) -> None:
    v = composition
    native = NativeUFW(v, monkeypatch)
    native.rules.extend(native.rule(*PORTS[index], comment=udp_comment if index == 1 else '') for index in manual_ports)
    before = [dict(rule.__dict__) for rule in native.rules]
    start(v)
    states = tuple('preexisting_not_owned' if index in manual_ports else 'added' for index in range(2))
    assert v.transactions.read_optional().firewall.states == states
    assert v.lifecycle.dispatch('Enable', os.getuid(), 'firewall', None) == {
        'firewall': 'clear', 'ports': dict(zip(('28443/tcp', '23478/udp'), states))}
    v.observers.close()
    expected = v.lifecycle.capture('Disable', os.getuid())
    v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected,
        revoke_succeeded=True)['outcome'] == 'off'
    assert [rule.__dict__ for rule in native.rules] == before
    assert len(native.commands) == 2 * (2 - len(manual_ports))


@pytest.mark.parametrize('collision', ['none', 'foreign', 'deny', 'log'])
def test_surviving_delete(composition: Any, monkeypatch: pytest.MonkeyPatch, collision: str) -> None:
    v = composition
    native = NativeUFW(v, monkeypatch)
    start(v)
    if collision != 'none':
        native.rules.append(native.rule(28443, 'tcp', comment='foreign',
            action='deny' if collision == 'deny' else 'allow', log=collision == 'log'))
    before = [dict(rule.__dict__) for rule in native.rules]
    native.keep_deleted_rule = True
    owner = f.HomeLANFirewall(v.transactions)
    with pytest.raises((ValueError, RuntimeError)):
        owner.cleanup()
    assert [rule.__dict__ for rule in native.rules] == before
    assert v.transactions.read_optional().firewall.states == ('remove_intent', 'added')
    assert owner.status(timeout=1) == {'28443/tcp': 'remove_intent', '23478/udp': 'added'}
    events = [json.loads(line) for line in v.path(str(AUDIT_PATH)).read_text().splitlines()]
    removal = [row for row in events if row['intent_id'] == events[-1]['intent_id']]
    assert removal[0]['event'] == 'turn_off'
    assert [row['stage'] for row in removal] == ['intent', 'uncertain']
    assert removal[-1]['outcome'] == 'uncertain'


@pytest.mark.parametrize('disposition', ['resume', 'cleanup'])
def test_interrupted_add(venue: Venue, monkeypatch: pytest.MonkeyPatch, disposition: str) -> None:
    v = venue
    v.coordinator().run(v.prepared)
    monkeypatch.setattr(f, 'selected_subnet', lambda dial: '192.168.1.0/24')
    native = NativeUFW(v, monkeypatch)
    native.crash_after_add = True
    with pytest.raises(Crash):
        f.HomeLANFirewall(v.transactions).enable()
    assert v.transactions.read_optional().firewall.states == ('add_intent', 'pending')
    assert len(native.rules) == 1
    fresh = f.HomeLANFirewall(type(v.transactions)(root=v.root, root_owner=v.owner_ids))
    if disposition == 'resume':
        fresh.enable()
        assert len(native.rules) == 2 and len(native.commands) == 2
    fresh.cleanup()
    assert native.rules == [] and v.transactions.read_optional().firewall.states == ('removed',) * 2


@pytest.mark.parametrize('failure', ['journal_commit', 'native_add'])
def test_failed_enable_rolls_back(composition: Any, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    v = composition
    native = NativeUFW(v, monkeypatch)
    native.discard_added_rule = failure == 'native_add'
    original = v.transactions._publish_record
    def fail_done(path: str, raw: bytes, **kwargs: Any) -> None:
        record = json.loads(raw)
        if failure == 'journal_commit' and record.get('firewall', {}).get('states') == ['added', 'pending']:
            raise OSError('synthetic lost journal commit')
        original(path, raw, **kwargs)
    # All store instances share the real publication method at this boundary.
    monkeypatch.setattr(type(v.transactions), '_publish_record', lambda self, path, raw, **kw: fail_done(path, raw, **kw))
    with pytest.raises(ActivationRefused):
        start(v)
    assert native.rules == []
    assert v.transactions.read_optional().firewall.states == ('removed',) * 2


@pytest.mark.parametrize('boundary', ['first-add', 'second-add', 'before-ready'])
@pytest.mark.parametrize('disposition', ['enable', 'disable'])
def test_interrupted_helper_enable(composition: Any, monkeypatch: pytest.MonkeyPatch,
                                  boundary: str, disposition: str) -> None:
    v = composition
    native = NativeUFW(v, monkeypatch)
    unrelated = native.rule(22, 'tcp', comment='founder unrelated', subnet='10.10.0.0/24')
    native.rules.append(unrelated)
    before = dict(unrelated.__dict__)
    if boundary == 'first-add':
        native.crash_after_add = True
    elif boundary == 'second-add':
        native.crash_port = 23478
    else:
        from runtime.remote_access.home_activation_coordinator import HomeActivationCoordinator
        publish = HomeActivationCoordinator.publish_ready
        def crash_ready(self: Any, **kwargs: Any) -> Any:
            monkeypatch.setattr(HomeActivationCoordinator, 'publish_ready', publish)
            raise Crash()
        monkeypatch.setattr(HomeActivationCoordinator, 'publish_ready', crash_ready)
    with pytest.raises(Crash):
        start(v)
    assert v.transactions.read_optional().firewall.states == {
        'first-add': ('add_intent', 'pending'), 'second-add': ('added', 'add_intent'),
        'before-ready': ('added', 'added')}[boundary]
    if disposition == 'enable':
        with pytest.raises(ActivationRefused):
            start(v)  # Existing Ruling 7 records uncertainty, never replays activation.
        assert v.receipts.current().phase == 'failed_uncertain'
        assert [rule.__dict__ for rule in native.rules] == [before]
        start(v)  # Explicit B7 observation recovers joined state, then acquires F3 rules.
        assert len(v.mints) == 1 and len(native.rules) == 3
        journal = v.transactions.read_optional().to_bytes()
        commands = list(native.commands)
        start(v)
        assert v.transactions.read_optional().to_bytes() == journal and native.commands == commands
    v.observers.close()
    expected = v.lifecycle.capture('Disable', os.getuid())
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'stop', expected)['outcome'] == 'in_progress'
    assert v.lifecycle.dispatch('Disable', os.getuid(), 'cleanup', expected, revoke_succeeded=True)['outcome'] == 'off'
    assert [rule.__dict__ for rule in native.rules] == [before]


def test_ready_refresh_keeps_firewall_journal(composition: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """An old READY receipt deliberately has no firewall member."""
    from runtime.remote_access.home_activation_backend import HelperLifecycleBackend
    from runtime.remote_access.home_activation_txn import TRANSACTION_PATH
    v = composition
    start(v)  # Official pre-F3 READY prestate, before any native firewall effect.
    v.path(TRANSACTION_PATH).write_bytes(replace(v.transactions.read_optional(), firewall=None).to_bytes())
    ready = v.receipts.current().to_bytes()
    assert 'firewall' not in json.loads(ready)
    native = NativeUFW(v, monkeypatch)
    start(v)  # The ordinary READY refresh acquires the two effects.
    assert v.receipts.current().to_bytes() == ready and len(v.mints) == 1
    firewall = v.transactions.read_optional().firewall
    assert firewall is not None
    assert firewall.states == ('added', 'added')
    fresh = HelperLifecycleBackend(v.io)
    for step in ('status', 'firewall'):
        assert fresh.dispatch('Enable', os.getuid(), step, None)['ports'] == {
            '28443/tcp': 'added', '23478/udp': 'added'}
    assert len(native.rules) == 2


@pytest.mark.parametrize('change', ['none', 'deleted', 'manual', 'deny', 'inactive', 'unavailable'])
def test_live_status_after_restart(composition: Any, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    from runtime.remote_access.home_activation_backend import HelperLifecycleBackend
    v = composition
    native = NativeUFW(v, monkeypatch)
    start(v)
    if change in ('deleted', 'manual', 'deny'):
        native.rules.pop(0)
    if change in ('manual', 'deny'):
        native.rules.insert(0, native.rule(28443, 'tcp', comment='', action='deny' if change == 'deny' else 'allow'))
    if change == 'inactive':
        native.active = False
    if change == 'unavailable':
        native.lock_error = errno.EROFS
    expected = {'none': 'added', 'deleted': 'unverified', 'manual': 'preexisting_not_owned',
                'deny': 'blocked_by_existing', 'inactive': 'unverified', 'unavailable': 'unverified'}[change]
    before = (v.transactions.read_optional().to_bytes(), v.path(str(AUDIT_PATH)).read_bytes(),
              [dict(rule.__dict__) for rule in native.rules], list(native.commands))
    result = HelperLifecycleBackend(v.io).dispatch('Enable', os.getuid(), 'firewall', None,
                                                  deadline=time.monotonic() + 2)
    assert result['ports'] == {'28443/tcp': expected,
        '23478/udp': 'unverified' if change in ('inactive', 'unavailable') else 'added'}
    if change in ('deleted', 'inactive', 'unavailable', 'deny'):
        assert result['firewall'] == 'unverified'
    assert (v.transactions.read_optional().to_bytes(), v.path(str(AUDIT_PATH)).read_bytes(),
            [rule.__dict__ for rule in native.rules], native.commands) == before


@pytest.mark.parametrize('availability', ['absent', 'inactive'])
def test_no_firewall_effect(venue: Venue, monkeypatch: pytest.MonkeyPatch, availability: str) -> None:
    v = venue
    v.coordinator().run(v.prepared)
    monkeypatch.setattr(f, 'selected_subnet', lambda dial: '192.168.1.0/24')
    monkeypatch.setattr(f, 'host_firewall', SimpleNamespace(observe_ufw=lambda **kw:
        host_firewall.UFWObservation('unknown', availability)))
    monkeypatch.setattr(f, '_ufw', lambda *a, **kw: pytest.fail('no firewall command allowed'))
    owner = f.HomeLANFirewall(v.transactions)
    owner.enable()
    assert set(owner.status(timeout=1).values()) == {'skipped_ufw_' + availability}
    owner.cleanup()


@pytest.mark.parametrize('state', ['pending', 'skipped_ufw_absent', 'skipped_ufw_inactive',
                                  'skipped_ufw_lock_unavailable'])
def test_interrupted_no_effect_cleanup(venue: Venue, monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    v = venue
    v.coordinator().run(v.prepared)
    monkeypatch.setattr(f, 'selected_subnet', lambda dial: '192.168.1.0/24')
    monkeypatch.setattr(f, 'host_firewall', SimpleNamespace(observe_ufw=lambda **kw:
        host_firewall.UFWObservation('unknown', 'absent')))
    monkeypatch.setattr(f, '_ufw', lambda *a, **kw: pytest.fail('no-effect cleanup requires no UFW or lock'))
    owner = f.HomeLANFirewall(v.transactions)
    owner.enable()
    # A pending plan is also durable proof that no native add was attempted.
    if state != 'skipped_ufw_absent':
        path = v.path('/var/lib/happyranch-remote-access/home-activation-txn.json')
        txn = v.transactions.read_optional()
        path.write_bytes(replace(txn, firewall=FirewallRecord(txn.firewall.subnet, (state,) * 2)).to_bytes())
    publish = v.transactions._publish_record
    def interrupt(path: str, raw: bytes, **kwargs: Any) -> None:
        publish(path, raw, **kwargs)
        # Same first cleanup-publication boundary: pre-fix remove_intent;
        # fixed no-effect cleanup commits removed directly.
        if json.loads(raw).get('firewall', {}).get('states', [None])[0] in ('remove_intent', 'removed'):
            raise Crash()
    with monkeypatch.context() as crash:
        crash.setattr(v.transactions, '_publish_record', interrupt)
        with pytest.raises(Crash):
            owner.cleanup()
    fresh = f.HomeLANFirewall(type(v.transactions)(root=v.root, root_owner=v.owner_ids))
    fresh.cleanup()
    fresh.cleanup()
    assert v.transactions.read_optional().firewall.states == ('removed',) * 2
    fresh.enable()  # Recovery permits a later Enable with UFW still absent.
    assert v.transactions.read_optional().firewall.states == ('skipped_ufw_absent',) * 2


def test_worker_posix_readback_lock(composition: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real_popen = subprocess.Popen
    native = NativeUFW(composition, monkeypatch)
    from ufw.util import create_lock, release_lock
    path = tmp_path / 'native.lock'
    path.touch()
    probe = "import fcntl,sys; f=open(sys.argv[1],'w');\ntry: fcntl.lockf(f,fcntl.LOCK_EX|fcntl.LOCK_NB);print('FREE')\nexcept BlockingIOError: print('HELD')"
    def held() -> bool:
        with real_popen((sys.executable, '-I', '-c', probe, str(path)), stdout=subprocess.PIPE) as process:
            output, _ = process.communicate(timeout=2)
        assert process.returncode == 0
        return output.strip() == b'HELD'
    tracking_lock, tracking_unlock, cli, match = native.lock, native.unlock, native.cli, native.Rule.match
    after_cli = False
    readbacks = []
    def lock(name: str) -> Any:
        tracking_lock(name)
        return create_lock(str(path))
    def unlock(handle: Any) -> None:
        release_lock(handle)
        tracking_unlock(handle)
    def nested_cli(*args: Any, **kwargs: Any) -> None:
        nonlocal after_cli
        after_cli = False
        assert held()
        inner = create_lock(str(path))
        release_lock(inner)  # The real CLI's process-wide POSIX unlock.
        assert not held()
        try:
            cli(*args, **kwargs)
        finally:
            after_cli = True
    def checked_match(left: Any, right: Any) -> int:
        if after_cli:
            readbacks.append(held())
            assert readbacks[-1], 'fresh rule readback lost the native POSIX lock'
        return match(left, right)
    monkeypatch.setattr(native, 'lock', lock)
    monkeypatch.setattr(native, 'unlock', unlock)
    monkeypatch.setattr(native, 'cli', nested_cli)
    monkeypatch.setattr(native.Rule, 'match', staticmethod(checked_match))
    try:
        start(composition)
    finally:
        assert readbacks and all(readbacks), 'fresh rule readback lost the native POSIX lock'
    assert composition.transactions.read_optional().firewall.states == ('added',) * 2


def test_worker_deadline_after_lock(composition: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    native = NativeUFW(composition, monkeypatch)
    monotonic, lock = time.monotonic, native.lock
    elapsed = 0.0
    def delayed_lock(path: str) -> Any:
        nonlocal elapsed
        handle = lock(path)
        elapsed += 9.0  # A blocking native lock outlasted this worker's 8 s cap.
        return handle
    monkeypatch.setattr(time, 'monotonic', lambda: monotonic() + elapsed)
    monkeypatch.setattr(native, 'lock', delayed_lock)
    with pytest.raises(ActivationRefused):
        start(composition)
    assert native.commands == [] and native.rules == []
    assert composition.transactions.read_optional().firewall.states == ('removed',) * 2


@pytest.mark.parametrize('owner', ['ufw', 'refresh'])
@pytest.mark.parametrize('termination', ['helper-timeout', 'native-timeout', 'successful-reply'])
def test_worker_lifetime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, termination: str, owner: str) -> None:
    """Real helper -> backend -> worker -> descendant; only temp-file effects."""
    from runtime.remote_access import helper_generation as generation
    gate, pids, effect, custody = (tmp_path / name for name in ('gate', 'pids', 'effect', 'custody'))
    custody.mkdir()
    descendant = ("import fcntl,os,pathlib; "
        f"pathlib.Path({str(pids)!r}).open('a').write(str(os.getpid())+'\\n'); "
        f"gate=open({str(gate)!r},'w'); fcntl.lockf(gate,fcntl.LOCK_EX); "
        f"pathlib.Path({str(effect)!r}).write_text('late native effect')")
    worker = ("import json,os,pathlib,subprocess,sys,time; json.load(sys.stdin); "
        f"pathlib.Path({str(pids)!r}).open('a').write(str(os.getpid())+'\\n'); "
        f"child=subprocess.Popen([sys.executable,'-I','-c',{descendant!r}]);\n"
        f"while len(pathlib.Path({str(pids)!r}).read_text().splitlines())<2: time.sleep(.005)\n"
        + ("child.wait(); " if termination != 'successful-reply' else '') +
        "print(json.dumps(dict(active=True,states=['missing','missing'],mutated=True)))")
    backend = ("import fcntl,inspect,json,os,sys; "
        f"sys.path.insert(0,{str(Path(__file__).resolve().parents[1])!r}); "
        "from runtime.remote_access import home_firewall as f; "
        f"fd=os.open({str(custody)!r},os.O_RDONLY|os.O_DIRECTORY); fcntl.flock(fd,fcntl.LOCK_EX); "
        f"f._WORKER={worker!r}; "
        # Signature compatibility lets exactly the same subprocess assertion
        # exercise the old owner; no production behavior is substituted.
        "kw={'custody_fd':fd} if 'custody_fd' in inspect.signature(f._ufw).parameters else {}; "
        f"print(json.dumps(f._ufw('add','192.168.1.0/24','192.168.1.40',0,timeout={.3 if termination == 'native-timeout' else 8},**kw)))")
    if owner == 'refresh':
        # Only the executable is harmless test code: run_native's worker,
        # supervisor, native subprocess and descriptor inheritance remain real.
        command = worker.replace('json.load(sys.stdin); ', '')
        backend = ("import fcntl,os,sys,time; "
            f"sys.path.insert(0,{str(Path(__file__).resolve().parents[1])!r}); "
            "from runtime.remote_access.home_address_refresh import run_native; "
            f"fd=os.open({str(custody)!r},os.O_RDONLY|os.O_DIRECTORY); fcntl.flock(fd,fcntl.LOCK_EX); "
            f"code,out=run_native([sys.executable,'-I','-c',{command!r}], "
            f"timeout={.3 if termination == 'native-timeout' else 8},deadline=time.monotonic()+8,custody_fd=fd); "
            "assert code==0; print(out.strip())")
    monkeypatch.setattr(generation, 'LIFECYCLE_COMMAND', (sys.executable, '-I', '-c', backend))
    libc = ctypes.CDLL(None, use_errno=True)
    previous = ctypes.c_int()
    assert libc.prctl(37, ctypes.byref(previous), 0, 0, 0) == 0
    assert libc.prctl(36, 1, 0, 0, 0) == 0  # Reap any pre-fix orphan ourselves.
    try:
        with gate.open('w') as locked:
            fcntl.lockf(locked, fcntl.LOCK_EX)
            result, category = None, None
            try:
                result = generation.HomeLifecycleClient('Enable', max(1000, os.getuid()))._call('enable', 'synthetic', .8)
            except generation.GenerationUnavailable as error:
                category = error.category
            assert pids.exists() and len(pids.read_text().splitlines()) == 2, 'native substitute never reached its lock'
            # A subsequent Turn off cannot enter until the original directory
            # flock is free. The supervisor must retain it while reaping native
            # workers after backend death; mere helper timeout is not cleanup.
            descriptor = os.open(custody, os.O_RDONLY | os.O_DIRECTORY)
            try:
                until = time.monotonic() + 2
                while True:
                    try:
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        assert time.monotonic() < until, 'native custody did not settle'
                        time.sleep(.01)
            finally:
                os.close(descriptor)
            fcntl.lockf(locked, fcntl.LOCK_UN)
        # The old worker writes after helper timeout when the lock is released.
        until = time.monotonic() + .4
        while not effect.exists() and time.monotonic() < until:
            time.sleep(.01)
        assert not effect.exists(), 'worker/descendant acted after operation timeout and released custody'
        if termination == 'successful-reply':
            assert result == dict(active=True, states=['missing', 'missing'], mutated=True)
        else:
            assert category == ('timeout' if termination == 'helper-timeout' else 'unknown')
        descriptor = os.open(custody, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(descriptor)
    finally:
        # Bounded cleanup of the deliberately failing pre-fix lifetime case.
        for pid in (map(int, pids.read_text().splitlines()) if pids.exists() else ()):
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass
        until = time.monotonic() + 2
        while time.monotonic() < until:
            try:
                waited, _ = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                break
            if not waited:
                time.sleep(.01)
        else:
            pytest.fail('subprocess custody cleanup did not reap all descendants')
        assert libc.prctl(36, previous.value, 0, 0, 0) == 0


@pytest.mark.parametrize('case', ['wide', 'public', 'missing', 'ambiguous'])
def test_rejected_subnet(venue: Venue, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    v = venue
    v.coordinator().run(v.prepared)
    ip = '8.8.8.8' if case == 'public' else v.prepared.dial_ip
    prefixes = () if case == 'missing' else (8 if case == 'wide' else 24,)
    addresses = (ip, ip) if case == 'ambiguous' else (ip,)
    interfaces = (LANInterface(2, True, False, addresses, prefixes * len(addresses)),)
    monkeypatch.setattr(f.headscale_service, 'collect_lan_inventory', lambda: (interfaces, (LANDefaultRoute(2, ip),)))
    monkeypatch.setattr(f, '_ufw', lambda *a, **kw: pytest.fail('rejected subnet must not execute UFW'))
    owner = f.HomeLANFirewall(v.transactions)
    owner.enable()
    assert set(owner.status(timeout=1).values()) == {'skipped_subnet_rejected'}
    owner.cleanup()


def test_kernel_prefix(composition: Any) -> None:
    interfaces, _ = f.headscale_service.collect_lan_inventory()
    assert interfaces[0].prefix_lengths[0] == 24
    assert f.selected_subnet('192.168.1.40') == '192.168.1.0/24'


def test_legacy_journal() -> None:
    from runtime.remote_access.home_activation_txn import Effect
    txn = HomeActivationTransaction(release_uid=1000, home_id='home', control_plane_id='control',
        connector_id='connector', activation_generation=7, operation_id='b' * 32,
        ca_der_sha256='c' * 64, dial_ip='192.168.1.40', phase='activating',
        effects=(Effect('preflight', 'intent', {}),))
    raw = txn.to_bytes()
    assert b'firewall' not in raw and HomeActivationTransaction.parse(raw).to_bytes() == raw
    updated = replace(txn, firewall=FirewallRecord('192.168.1.0/24', ('pending',) * 2))
    validate_transaction_transition(txn, updated)
    assert HomeActivationTransaction.parse(updated.to_bytes()) == updated


@pytest.mark.parametrize('ports', [
    {'28443/tcp': 'preexisting_not_owned', '23478/udp': 'blocked_by_existing'},
    {'28443/tcp': 'skipped_ufw_lock_unavailable', '23478/udp': 'skipped_ufw_lock_unavailable'},
], ids=['collision', 'lock-unavailable'])
def test_status_ports(ports: dict[str, str]) -> None:
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('connection_f3', Path(__file__).parents[1] / 'packaging/linux/desktop/connection_contract.py')
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    parser = module.Protocol(Path(__file__).parents[1] / 'protocol/native-connection-bridge.v1.json')
    snapshot = dict(setup='ready', runtime='available', observation='known', devices=[],
        pending=None, selected=None, inviteState='unknown', expiresAt=None)
    value = status_v2.StatusV2(setup=status_v2.SetupObservation(status_v2.SetupPhase.READY, 0),
        firewall=status_v2.FirewallObservation(status_v2.FirewallState.UNVERIFIED, 0))
    raw = status_v2.encode(value)
    # The published per-port field remains a closed current-port set on both boundaries.
    for invalid in (
        {'8443/tcp': 'added', '3478/udp': 'added'},
        {'28443/tcp': 'added'},
        {'28443/tcp': 'added', '3478/udp': 'added'},
        {**ports, '8443/tcp': 'added'},
        {'28443/tcp': 'unknown', '23478/udp': 'added'},
    ):
        detail = json.loads(raw)
        detail['firewall']['ports'] = invalid
        malformed = json.dumps(detail)
        with pytest.raises(status_v2.StatusError):
            status_v2.decode(malformed.encode())
        with pytest.raises(ValueError):
            parser.host_details(snapshot, malformed)
    value = replace(value, firewall=status_v2.FirewallObservation(status_v2.FirewallState.UNVERIFIED, 0, ports))
    raw = status_v2.encode(value)
    assert status_v2.decode(raw) == value
    # Native host Status parser is the public display boundary.
    assert parser.host_details(snapshot, raw.decode())['firewallPorts'] == ports


@pytest.mark.parametrize('step', ['firewall', 'status'])
def test_status_journal_without_ufw(step: str, composition: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    v = composition
    NativeUFW(v, monkeypatch)
    start(v)
    before = v.transactions.read_optional().to_bytes(), v.path(str(AUDIT_PATH)).read_bytes()
    calls = []

    def unavailable(*args: Any, **kwargs: Any) -> dict:
        calls.append(args)
        raise f.subprocess.TimeoutExpired('ufw', kwargs['timeout'])

    monkeypatch.setattr(f, '_ufw', unavailable)
    result = v.lifecycle.dispatch('Enable', os.getuid(), step, None,
                                  deadline=time.monotonic() + .1)
    assert result == {('firewall' if step == 'firewall' else 'setup'):
                      ('clear' if step == 'firewall' else 'ready'),
                      'ports': {'28443/tcp': 'added', '23478/udp': 'added'}}
    if step == 'status':
        from runtime.remote_access.helper_generation import HomeLifecycleClient
        monkeypatch.setattr(HomeLifecycleClient, '_call', lambda *args: result)
        assert HomeLifecycleClient('Enable', os.getuid()).setup_status(.1) == result
    assert calls == []
    assert (v.transactions.read_optional().to_bytes(), v.path(str(AUDIT_PATH)).read_bytes()) == before


@pytest.mark.parametrize('refusal', ['unauthenticated', 'already_ready'])
def test_refused_enable_keeps_rules(composition: Any, monkeypatch: pytest.MonkeyPatch, refusal: str) -> None:
    v = composition
    native = NativeUFW(v, monkeypatch)
    start(v)
    before = v.transactions.read_optional().to_bytes()
    rules = [dict(rule.__dict__) for rule in native.rules]
    with pytest.raises(ActivationRefused):
        HomeActivationBackend(io=v.io).enable(expected_generation=v.receipts.current().activation_generation,
                                              authenticated=refusal == 'already_ready')
    assert [rule.__dict__ for rule in native.rules] == rules
    assert v.transactions.read_optional().to_bytes() == before
