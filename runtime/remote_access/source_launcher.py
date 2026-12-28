"""Unprivileged /usr/bin/python3 -I entry for the installed companion.

The installed copy needs its fixed source_files sibling. No target arguments,
caller-provided FDs or environment-selected bus. No activation operation here.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
from xml.etree import ElementTree

from gi.repository import Gio, GLib

BUS = "ai.happyranch.RemoteAccess1"
OBJECT = "/ai/happyranch/RemoteAccess1/Source"
INTERFACE = BUS + ".Source1"
PROFILE = "source-launch-v1"
DBUS = "org.freedesktop.DBus"


def _call(bus, method, owner=None, *, timeout=2000, subject=BUS):
    if owner is None:
        args = (DBUS, "/org/freedesktop/DBus", DBUS, method, GLib.Variant("(s)", (subject,)))
    else:
        args = (owner, OBJECT, INTERFACE, method, None)
    return bus.call_sync(*args, None, Gio.DBusCallFlags.NO_AUTO_START, timeout, None).unpack()


def _activate(bus: Gio.DBusConnection) -> str:
    # Start only the fixed service. Never activate a replacement while
    # rechecking an in-progress launch.
    if _call(bus, "NameHasOwner") == (True,):
        return _owner(bus)
    result, = bus.call_sync(DBUS, "/org/freedesktop/DBus", DBUS, "StartServiceByName",
                            GLib.Variant("(su)", (BUS, 0)), GLib.VariantType.new("(u)"),
                            Gio.DBusCallFlags.NO_AUTO_START, 15000, None).unpack()
    if result not in (1, 2):
        raise ValueError
    return _owner(bus)


def _owner(bus):
    name, = _call(bus, "GetNameOwner")
    uid, = _call(bus, "GetConnectionUnixUser", subject=name)
    if uid != 0 or not name.startswith(":"):
        raise ValueError
    return name


def _require_interface(bus, owner):
    xml, = bus.call_sync(owner, OBJECT, "org.freedesktop.DBus.Introspectable", "Introspect",
                         None, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None).unpack()
    if len(xml) > 65536:
        raise ValueError
    interface, = ElementTree.fromstring(xml).findall(f"interface[@name='{INTERFACE}']")
    for method, count in (("Arm", 3), ("Verify", 1), ("Enable", 1)):
        entry, = interface.findall(f"method[@name='{method}']")
        if [(arg.get("direction"), arg.get("type")) for arg in entry.findall("arg")] != [("out", "s")] * count:
            raise ValueError


def _launch(bus):
    status = "No local launch attempted."
    reason = "matching installed companion required"
    child = None
    try:
        spec = importlib.util.spec_from_file_location("source_files", Path(__file__).with_name("source_files.py"))
        files = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(files)
        home = files.user_home()
        timeout = os.environ.get("HAPPYRANCH_DAEMON_START_TIMEOUT", "120")
        files.require(re.fullmatch("[1-9][0-9]*", timeout) is not None)
        timeout = int(timeout)
        files.require(timeout <= 2_147_483)
        owner = _activate(bus)
        _require_interface(bus, owner)
        reason = "check source registration, loopback settings and existing daemon"
        result = subprocess.run(["uv", "run", "python", "-m", "runtime.daemon.source_home"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=timeout, check=True)
        files.require(re.fullmatch(rb"[0-9a-f]{64}\n", result.stdout) is not None)
        reason = "matching, available companion required"
        profile, address, challenge = _call(bus, "Arm", owner, timeout=30000)
        files.require(profile == PROFILE and _owner(bus) == owner)
        frame = (address + challenge).encode("ascii") + result.stdout[:-1]
        files.require(len(address) == 64 and re.fullmatch(b"[0-9a-f]{192}", frame) is not None)
        reason = "local startup refused"
        with files.directory(home, os.getuid(), private=True) as folder:
            files.inspect_file(folder, "daemon.log", os.getuid(), missing=True)
            fd = os.open("daemon.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
                         | os.O_NONBLOCK, 0o600, dir_fd=folder)
            with os.fdopen(fd, "ab") as log:
                info, _ = files.inspect_file(folder, "daemon.log", os.getuid())
                files.require(info == files.signature(os.fstat(fd)) and _owner(bus) == owner)
                child = subprocess.Popen(["uv", "run", "python", "-m", "runtime.daemon",
                                          "--reader-guarded-start=online-team-move@3", "--source-home-v1"],
                                         stdin=subprocess.PIPE, stdout=log, stderr=log,
                                         start_new_session=True, umask=0o077)
        status = "Local launch unknown. Check locally before retrying."
        reason = "launch proof unavailable or expired"
        with child.stdin:
            child.stdin.write(frame)
        if (_call(bus, "Verify", owner, timeout=timeout * 1000) == ("local-ready",)
                and owner == _owner(bus) and child.poll() is None):
            status = "Local daemon ready."
            try:
                result = _call(bus, "Enable", owner, timeout=122000)
                if owner == _owner(bus) and result in (("proof-transferred",), ("unavailable",)):
                    reason = "activation unavailable in this version"
                else:
                    reason = "handoff unknown"
            except (Exception, KeyboardInterrupt):
                status = "Local daemon was ready. Current state unknown."
                reason = "authorization or handoff unconfirmed"
            if child.poll() is not None:
                status = "Local launcher exited."
    except (Exception, KeyboardInterrupt):
        if child is not None:
            status = ("Local launcher exited." if child.poll() is not None
                      else "Local launch unknown. Check locally before retrying.")
    print(f"{status} Home refused ({reason}).", file=sys.stderr)
    return 1


def main():
    if len(sys.argv) == 1 and sys.platform == "linux" and os.getuid() == os.geteuid() >= 1000:
        try:
            flags = Gio.DBusConnectionFlags
            bus = Gio.DBusConnection.new_for_address_sync(
                "unix:path=/run/dbus/system_bus_socket",
                flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None)
            try:
                return _launch(bus)
            finally:
                try:
                    bus.close_sync(None)
                except Exception:
                    pass  # The local outcome was already reported.
        except Exception:
            pass
    print("Home companion unavailable. No local launch attempted.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
