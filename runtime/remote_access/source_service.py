"""Source1. Only the original bus sender can advance one bounded attempt."""
from __future__ import annotations

import os
from pathlib import Path
import select
import socket
import threading
import time
import uuid
from typing import Any

from gi.repository import Gio, GLib

BUS = 'ai.happyranch.RemoteAccess1'
OBJECT = '/ai/happyranch/RemoteAccess1/Source'
INTERFACE = BUS + '.Source1'
ACTION = 'ai.happyranch.remote-access.enable-source'
XML = f'''<node><interface name="{INTERFACE}">
<method name="Arm"><arg type="s" direction="out"/><arg type="s" direction="out"/>
<arg type="s" direction="out"/></method>
<method name="Verify"><arg type="s" direction="out"/></method>
<method name="Enable"><arg type="s" direction="out"/></method>
</interface></node>'''


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError('source unavailable')


def _desktop(connection: Gio.DBusConnection, uid: int, pid: int) -> str:
    service = 'org.freedesktop.login1'
    path, = connection.call_sync(service, '/org/freedesktop/login1', service + '.Manager',
        'GetSessionByPID', GLib.Variant('(u)', (pid,)), GLib.VariantType.new('(o)'),
        Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()
    state, = connection.call_sync(service, path, 'org.freedesktop.DBus.Properties',
        'GetAll', GLib.Variant('(s)', (service + '.Session',)), GLib.VariantType.new('(a{sv})'),
        Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()
    _require(state['User'][0] == uid and state['Active'] is True and state['Remote'] is False
             and state['Class'] == 'user' and state['Type'] in ('wayland', 'x11'))
    return path


def _launcher(pid: int, module: Any) -> None:
    process = Path('/proc') / str(pid)
    with (process / 'cmdline').open('rb') as command:
        _require(command.read(512) == b'/usr/bin/python3\0-I\0/' + module.inventory.LAUNCHER.encode() + b'\0')
    _require(os.path.samefile(process / 'exe', '/usr/bin/python3'))
    for name in (*module.inventory.COMPANION, module.inventory.PREFIX + '/' + module.inventory.MANIFEST):
        _require(os.path.samefile(process / 'root' / name, '/' + name))


# The fixed entry supplies the verified watcher and its dependencies.
watcher: Any


class Attempt:
    """Main-context phase changes, blocking proof work on one worker at a time."""

    method = 'SourceEnable'

    def __init__(self, helper: Any, sender: str) -> None:
        self.helper, self.sender = helper, sender
        self.phase = 'Arm'
        self.message = None
        self.arm = None
        self.cancellation_id = uuid.uuid4().hex
        self.lost = threading.Event()
        self.decision = threading.Lock()
        self.committed = False
        self.deadline = time.monotonic() + 30
        self.timer = 0
        self.pending = False
        self.pin = None
        self.consumer = None
        self.monitor = None

    def current(self) -> None:
        _require(not self.lost.is_set() and self.helper.inflight is self
                 and not self.helper.exit_requested and time.monotonic() < self.deadline)

    def check(self, watcher_pid: int | None = None) -> None:
        # Called with the actual activation and parent flocks. No retained
        # inventory result, caller PID or policy decision replaces a recheck.
        self.current()
        helper = self.helper
        module = self.module
        _require(helper._activation() == self.activation and module.build() == self.build)
        fd = helper.audit._directory()
        try:
            _require(os.path.samestat(os.fstat(fd), os.fstat(self.pin)))
            state = module.inventory.inspect(module.PREFIX, held=fd,
                resident=(helper.connection.get_unique_name(), watcher_pid))
            _require(state == 'free-matching')
        finally:
            os.close(fd)
        helper.check_service_mounts(self.method)
        _launcher(self.pid, module)
        _require(self.desktop == _desktop(helper.connection, self.uid, self.pid))
        _require(self.authority and helper.authority.get_name_owner() == self.authority
                 and helper._uid(self.authority) == 0)
        if self.consumer is None:
            self.consumer = module.backend(self.build)
        _require(self.consumer.preflight(self.uid) is True)
        _require(helper._activation() == self.activation and module.build() == self.build)
        if self.arm is not None:
            self.arm.resolve()
        _require(module.proof._sender(helper.connection, self.sender) == (self.uid, self.pid))
        _require(helper._activation() == self.activation and module.build() == self.build)
        self.current()

    def _arm(self) -> tuple[str, ...]:
        helper = self.helper
        self.module = watcher
        self.build = helper.source_build
        _require(self.build is not None and self.module.build() == self.build)
        self.uid, self.pid = self.module.proof._sender(helper.connection, self.sender)
        self.desktop = _desktop(helper.connection, self.uid, self.pid)
        self.authority = helper.authority.get_name_owner()
        with helper.audit.admission():
            self.activation = helper._activation()
            # An independent O_PATH pin retains the inode across the prompt
            # without keeping the admission flock or borrowing authority.
            directory = helper.audit._directory()
            try:
                self.pin = os.open('.', os.O_PATH | os.O_DIRECTORY, dir_fd=directory)
            finally:
                os.close(directory)
            self.check()
            self.arm = self.module.proof.Arm(helper.connection, self.sender)
            self.arm._current()
            _require(self.arm.uid == self.uid and self.arm._launcher == self.pid
                     and helper._activation() == self.activation and self.module.build() == self.build)
            self.current()
            return self.arm.reply()

    def _intact(self) -> bool:
        # Never consume a reply intended for a worker or the receiving watcher.
        # A zero-time poll also covers loss queued before main-loop dispatch.
        if self.monitor is None:
            return True
        pidfd, channel = self.monitor
        poll = select.poll()
        poll.register(pidfd, select.POLLIN)
        poll.register(channel, select.POLLRDHUP)
        return not poll.poll(0)

    def _commit(self, peer: socket.socket, operation: bytes) -> None:
        self.arm._current()
        # Cancellation and the sole nonblocking commit packet are ordered
        # together. No filesystem, manager or bus wait under this lock.
        with self.decision:
            self.current()
            self.arm._valid()
            _require(self._intact())
            _require(peer.send(b'C' + operation, socket.MSG_DONTWAIT) == 17)
            self.committed = True

    def _work(self, phase: str) -> None:
        try:
            if phase == 'Arm':
                result = self._arm()
            elif phase == 'Verify':
                self.arm.verify(self.sender)
                self.monitor = self.arm._pidfd, self.arm._channel.fileno()
                with self.helper.audit.admission():
                    self.check()
                result = ('local-ready',)
            elif phase == 'Enable':
                with self.helper.audit.admission():
                    self.check()
                result = ()
            else:
                _require(phase == 'Transfer')
                with self.helper.audit.admission():
                    self.check()
                    self.module.transfer(self.arm, self.build, bytes.fromhex(self.cancellation_id),
                                         self.check, self._commit)
                result = ('proof-transferred',)
        except Exception:
            result = None
        GLib.idle_add(self._done, phase, result)

    def start(self, phase: str, message: Gio.DBusMessage) -> None:
        self.message = message
        self.phase = 'working'
        if phase == 'Arm':
            self.timer = GLib.timeout_add(200, self._tick)
        try:
            threading.Thread(target=self._work, args=(phase,), daemon=True).start()
        except Exception:
            self.finish()

    def _done(self, phase: str, result: tuple | None) -> bool:
        if self.helper.inflight is not self:
            return False
        try:
            self.current()
            _require(result is not None and (self.committed or self._intact()))
            if phase == 'Enable':
                self._prompt()
                return False
            if phase == 'Arm':
                self.deadline = self.arm._deadline
            self.arm._valid()
            reply = self.message.new_method_reply()
            reply.set_body(GLib.Variant('(sss)' if phase == 'Arm' else '(s)', result))
            self.helper.connection.send_message(reply, Gio.DBusSendMessageFlags.NONE)
            self.message = None
            if phase == 'Transfer':
                self.finish()
            else:
                self.phase = 'Verify' if phase == 'Arm' else 'Enable'
        except Exception:
            self.finish()
        return False

    def _prompt(self) -> None:
        self.deadline = min(self.deadline, time.monotonic() + self.helper.deadline)
        self.current()
        _require(self.helper.authority.get_name_owner() == self.authority)
        timeout = max(1, int((self.deadline - time.monotonic()) * 1000))
        _require(self._intact())
        self.phase = 'authorizing'
        self.helper.authority.call('CheckAuthorization', GLib.Variant('((sa{sv})sa{ss}us)', (
            ('system-bus-name', {'name': GLib.Variant('s', self.sender)}),
            ACTION, {}, 1, self.cancellation_id)), Gio.DBusCallFlags.NONE,
            timeout + 2000, None, self.helper._authorized, self)
        self.pending = True

    def authorized(self, terminal: bool, granted: bool) -> None:
        if self.helper.inflight is not self:
            return
        if not terminal:
            self.cancel()
            return
        self.pending = False
        if granted and not self.lost.is_set() and self._intact() and time.monotonic() < self.deadline:
            self.start('Transfer', self.message)
        else:
            self.finish()

    def _tick(self) -> bool:
        if time.monotonic() >= self.deadline or self.helper.connection.is_closed() or not self._intact():
            self.cancel()
        return self.helper.inflight is self

    def cancel(self) -> None:
        with self.decision:
            if self.committed or self.lost.is_set():
                return
            self.lost.set()
        if self.arm is not None:
            self.arm._lost.set()
        if self.pending:
            # Like B8, transport uncertainty seals the global mutation slot
            # until a terminal authorization or cancellation acknowledgement.
            try:
                self.helper.authority.call('CancelCheckAuthorization',
                    GLib.Variant('(s)', (self.cancellation_id,)), Gio.DBusCallFlags.NONE,
                    2000, None, self.helper._cancelled, self)
            except Exception:
                return
        elif self.phase != 'working':
            self.finish()

    def finish(self) -> None:
        if self.helper.inflight is not self:
            return
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.arm is not None:
            self.arm.close()
        if self.pin is not None:
            os.close(self.pin)
            self.pin = None
        self.helper.release(self)
        if self.message is not None:
            self.helper._error(self.message, 'unavailable')


def owner_changed(connection: Gio.DBusConnection, sender: str, path: str, interface: str,
                  signal: str, parameters: GLib.Variant, helper: Any) -> None:
    attempt = helper.inflight
    if isinstance(attempt, Attempt):
        name, old, new = parameters.unpack()
        if old and name in (attempt.sender, BUS, 'org.freedesktop.PolicyKit1'):
            attempt.cancel()


def dispatch(helper: Any, message: Gio.DBusMessage, arrival: tuple) -> bool:
    method, sender = message.get_member(), message.get_sender()
    slot, phase = arrival
    fds = message.get_unix_fd_list()
    if (helper.exit_requested or message.get_interface() != INTERFACE or message.get_signature()
            or (fds is not None and fds.get_length()) or not sender or not sender.startswith(':')
            or message.get_destination() != helper.connection.get_unique_name()
            or message.get_flags() & Gio.DBusMessageFlags.NO_REPLY_EXPECTED):
        helper._error(message, 'invalid-request')
    elif method == 'Arm' and slot is None:
        attempt = Attempt(helper, sender)
        if helper.try_claim(attempt):
            attempt.start(method, message)
        else:
            helper._error(message, 'busy')
    elif (isinstance(slot, Attempt) and slot is helper.inflight and slot.sender == sender
          and method in ('Verify', 'Enable') and slot.phase == phase == method):
        slot.start(method, message)
    else:
        helper._error(message, 'busy')
    return False
