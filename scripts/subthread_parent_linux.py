"""One disposable Linux venue for the ordinary Sub-thread parent control."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from typing import Callable
from uuid import uuid4

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from scripts.qa import runtime_copy as qa
from scripts.qa.runtime_copy import require

CG = Path("/sys/fs/cgroup")
USER = Path(f"/run/user/{os.getuid()}")
ROOT = Path("/tmp/parent-source")
CONTROL = Path("/tmp/control")
NS = ("pid", "user", "mnt", "cgroup", "ipc", "net", "uts")
RECEIVER = "scripts/subthread_parent_receiver.py"
DIGEST = "c498d32477e885c56394e0429256d9b1382964c712f4ba7e88cb40322025aa46"
BASE = {"LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"}
BUS = {"XDG_RUNTIME_DIR": str(USER), "DBUS_SESSION_BUS_ADDRESS": f"unix:path={USER}/bus"}


def identity(path: Path) -> list[int]:
    info = path.stat()
    return [info.st_dev, info.st_ino]


def until(condition: Callable[[], bool], code: str, seconds: int = 15) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        require(time.monotonic() < deadline, code)
        time.sleep(.05)


def report(directory: Path, name: str, data: dict) -> None:
    pending = directory / (name + ".pending")
    qa.write_json(pending, data)
    pending.rename(directory / name)


def controllers(group: Path, manifest: dict, scratch: Path) -> None:
    """Evacuate only the stopped-at-barrier launcher and its bwrap tree."""
    def members() -> set[int]:
        return set(map(int, (group / "cgroup.procs").read_text().split()))

    def owner(pid: int) -> tuple[int, str]:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return int(fields[1]), fields[19]

    original = members()
    require(os.getpid() in original and 2 <= len(original) <= 16, "membership")
    tree = {pid: owner(pid) for pid in original}
    for pid in original:
        for _ in original:
            if pid == os.getpid():
                break
            pid = tree[pid][0]
        require(pid == os.getpid(), "foreign_member")
    require(identity(group) == manifest["cgroup"] and members() == original, "scope_changed")
    leaf = group / "init.scope"
    leaf.mkdir()
    for pid in original:
        require(pid in members() and owner(pid) == tree[pid] and identity(group) == manifest["cgroup"],
                "member_changed")
        (leaf / "cgroup.procs").write_text(str(pid))
    require(not members() and set(map(int, (leaf / "cgroup.procs").read_text().split())) == original,
            "membership_readback")
    report(scratch, "moved", {"count": len(original)})


def scope(scratch: Path, unit: str, streams: bool) -> None:
    relative = Path(Path("/proc/self/cgroup").read_text().strip().removeprefix("0::"))
    require(re.fullmatch(r"parenttest-[a-f0-9]{32}\.scope", unit) and relative.name == unit
            and relative.is_absolute() and ".." not in relative.parts, "wrong_scope")
    group = CG / relative.relative_to("/")
    require((group / "cgroup.procs").read_text().split() == [str(os.getpid())], "scope_not_exclusive")
    qa.OWNED_CGROUP = relative
    python = Path(sys.executable)
    base = Path(sys.base_prefix).resolve(strict=True)
    alias = python.readlink().parent.parent
    require(alias.is_absolute() and alias.resolve(strict=True) == base and
            python.resolve(strict=True).is_relative_to(base / "bin"), "python_target")
    manifest = dict(host_pid=os.getpid(), namespaces={n: os.readlink("/proc/self/ns/" + n) for n in NS},
                    cgroup=identity(group), group=str(group), python=identity(python), source=identity(SOURCE),
                    digest=DIGEST, streams=streams)
    report(scratch, "manifest", manifest)
    argv = ["/usr/bin/bwrap", "--die-with-parent", "--new-session", "--unshare-user", "--uid",
            str(os.getuid()), "--gid", str(os.getgid()), "--unshare-pid", "--unshare-cgroup",
            "--unshare-ipc", "--unshare-net", "--unshare-uts", "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--ro-bind", "/sys", "/sys", "--tmpfs", "/home", "--tmpfs", "/run",
            "--tmpfs", "/tmp", "--tmpfs", "/var", "--symlink", "/run", "/var/run",
            "--proc", "/proc", "--dev", "/dev", "--bind", str(group), str(CG),
            "--bind", str(scratch), str(CONTROL), "--ro-bind", str(SOURCE), str(ROOT)]
    for file in ("passwd", "group", "nsswitch.conf", "machine-id", "ld.so.cache", "os-release"):
        argv += ["--ro-bind", "/etc/" + file, "/etc/" + file]
    for target in sorted({base, alias}):
        argv += ["--ro-bind", str(base), str(target)]
    argv += ["--clearenv"]
    for key, value in dict(BASE, HOME="/tmp/home", TMPDIR="/tmp", HAPPYRANCH_PROJECT_ROOT=str(ROOT),
                           HAPPYRANCH_DAEMON_HOME="/tmp/daemon").items():
        argv += ["--setenv", key, value]
    argv += ["--chdir", str(ROOT), str(ROOT / ".venv/bin/python"), "-IB",
             str(ROOT / "scripts" / Path(__file__).name), "inside"]
    started = None
    child = subprocess.Popen(argv)
    try:
        until(lambda: (scratch / "ready").exists() or child.poll() is not None, "namespace_timeout", 30)
        require(child.poll() is None and json.loads((scratch / "ready").read_text()) == manifest["namespaces"],
                "namespace_refused")
        controllers(group, manifest, scratch)
        started = time.monotonic()
        require(child.wait(timeout=210) == 0, "private_control_failed")
    finally:
        qa.stop_owned(child)
        report(scratch, "bwrap", {"exit": child.returncode, "wait_ms": int(1000 * (time.monotonic() - started))
                                   if started is not None else None})


def isolated(manifest: dict) -> None:
    require(set(manifest["namespaces"]) == set(NS), "incomplete_namespace_proof")
    qa.inner_preflight(manifest)
    # A same-PID-namespace observation must refuse before any fixture exists.
    bad = dict(manifest, namespaces=dict(manifest["namespaces"], pid=os.readlink("/proc/self/ns/pid")))
    try:
        qa.inner_preflight(bad)
    except qa.QaRefusal as exc:
        require(str(exc) == "namespace_not_private", "wrong_refusal")
    else:
        raise qa.QaRefusal("isolation_accepted")
    require(not Path("/tmp/ledger").exists(), "premature_receiver")
    require(any(line.split()[4] == "/tmp" and " - tmpfs " in line
                for line in Path("/proc/self/mountinfo").read_text().splitlines()), "tmp_not_private")
    require(SOURCE == ROOT and identity(ROOT) == manifest["source"] and
            identity(Path(sys.executable)) == manifest["python"] and
            all(os.statvfs(p).f_flag & os.ST_RDONLY for p in (SOURCE, sys.executable, sys.base_prefix)),
            "mount_identity")
    require(identity(CG) == manifest["cgroup"] and Path("/proc/self/cgroup").read_text().strip() == "0::/",
            "wrong_cgroup_root")
    require(not Path("/run/systemd/system").exists() and not any(Path("/run").iterdir())
            and not Path.home().exists() and not Path("/tmp/daemon").exists(), "ambient_state")
    qa.OWNED_CGROUP = Path("/")
    report(CONTROL, "ready", manifest["namespaces"])
    until(lambda: (CONTROL / "moved").is_file(), "root_evacuation")
    required = {"memory", "cpu", "pids"}
    require(Path("/proc/self/cgroup").read_text().strip() == "0::/init.scope"
            and not (CG / "cgroup.procs").read_text().strip()
            and required <= set((CG / "cgroup.controllers").read_text().split()), "delegation")
    (CG / "cgroup.subtree_control").write_text("+cpu +memory +pids")
    require(required <= set((CG / "cgroup.subtree_control").read_text().split()), "controllers")
    qa.system_manager_endpoints_hidden()
    status = qa.command(["systemctl", "--system", "is-system-running"], 5)
    require(status.stdout.strip() == "offline", "system_manager_visible")


def manager_ready(bus: subprocess.Popen, manager: subprocess.Popen) -> bool:
    require(bus.poll() is None and manager.poll() is None, "private_manager_exit")
    for path, child in ((USER / "bus", bus), (USER / "systemd/private", manager)):
        if not path.is_socket():
            return False
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(1)
            client.connect(str(path))
            pid, uid, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            require(pid == child.pid and uid == os.getuid() and child.poll() is None, "wrong_peer")
    return qa.command(["systemctl", "--user", "is-system-running"], 2).returncode == 0


def inside() -> None:
    manifest = json.loads((CONTROL / "manifest").read_text())
    isolated(manifest)
    for path in (Path.home(), USER, Path("/run/systemd/system"), Path("/run/units")):
        path.mkdir(mode=0o700, parents=True)
    Path("/run/units/default.target").write_text("[Unit]\nDescription=Private test target\n")
    os.environ.update(BUS, SYSTEMD_UNIT_PATH="/run/units", XDG_CONFIG_HOME="/run/config",
                      XDG_CONFIG_DIRS="/run/no-config", XDG_DATA_HOME="/run/data")
    manager = bus = None
    try:
        bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", f"--address=unix:path={USER}/bus"])
        until(lambda: (USER / "bus").is_socket() or bus.poll() is not None, "bus_timeout")
        require(bus.poll() is None, "bus_exit")
        manager = subprocess.Popen(["/usr/lib/systemd/systemd", "--user", "--unit=default.target",
                                    "--log-target=console"])
        until(lambda: manager_ready(bus, manager), "manager_timeout")
        qa.system_manager_endpoints_hidden()
        from scripts.test_subthread_parent import entries, exercise
        try:
            facts = exercise(manifest["digest"], manifest["streams"])
        finally:
            pids, versions = entries()
            report(CONTROL, "counts", {"entries": len(pids), "versions": versions})
        require(manager_ready(bus, manager), "lost_manager")
        report(CONTROL, "facts", facts)
    finally:
        try:
            qa.stop_owned(manager)
        finally:
            qa.stop_owned(bus)
        report(CONTROL, "reaped", {"bus": bus.returncode if bus else None,
                                    "manager": manager.returncode if manager else None})


def reap_launcher(child: subprocess.Popen, unit: str) -> None:
    if child.poll() is not None:
        return
    # systemd-run --scope execs our launcher. Never signal an
    # unqualified member, a unit by name, or a PID from a file.
    try:
        relative = Path(Path(f"/proc/{child.pid}/cgroup").read_text().strip().removeprefix("0::"))
        root = relative.parent if relative.name == "init.scope" else relative
        require(root.is_absolute() and ".." not in root.parts and root.name == unit, "unproven_owner")
        qa.OWNED_CGROUP = root
        qa.signal_owned(child, "kill")
    finally:
        child.wait(timeout=10)


def check_absent(child: subprocess.Popen, scratch: Path, unit: str, env: dict) -> None:
    group = CG / qa.OWNED_CGROUP.relative_to("/") if qa.OWNED_CGROUP else None

    def gone() -> bool:
        result = subprocess.run(["systemctl", "--user", "list-units", "--all", "--no-legend", "--plain", unit],
                                env=env, capture_output=True, timeout=3)
        return result.returncode == 0 and not result.stdout.strip() and (group is None or not group.exists())

    try:
        manifest = scratch / "manifest"
        if manifest.is_file():
            recorded = Path(json.loads(manifest.read_text())["group"])
            require(recorded.is_relative_to(CG) and ".." not in recorded.parts and recorded.name == unit
                    and group in (None, recorded), "scope_path_changed")
            group = recorded
    finally:
        until(gone, "scope_not_absent")
        print("scope exit", child.returncode, "unit absent", "cgroup absent" if group else "cgroup unknown")
    require(group is not None and child.returncode is not None, "scope_closure_unproven")


def run(streams: bool) -> None:
    require(os.getuid() != 0 and sys.flags.isolated and __debug__ and
            Path(sys.prefix) == SOURCE / ".venv" and Path.cwd() == SOURCE, "locked_checkout_required")
    tmp = Path(os.environ["TMPDIR"])
    require(tmp.resolve(strict=True) == tmp and tmp.stat().st_uid == os.getuid()
            and tmp.stat().st_mode & 0o077 == 0, "private_scratch_required")
    require(dict(os.environ) == dict(BASE, HOME=str(tmp), TMPDIR=str(tmp)), "unexpected_environment")
    require((SOURCE / RECEIVER).resolve(strict=True) == SOURCE / RECEIVER and
            hashlib.sha256((SOURCE / RECEIVER).read_bytes()).hexdigest() == DIGEST, "receiver_digest")
    lock = os.open(tmp, os.O_DIRECTORY | os.O_RDONLY)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    require(not any(tmp.glob("parenttest-*")), "prior_scratch")
    unit = "parenttest-" + uuid4().hex + ".scope"
    scratch = Path(tempfile.mkdtemp(prefix=unit + "-", dir=tmp))
    report(scratch, "owner", {"pid": os.getpid(), "unit": unit, "identity": identity(scratch)})
    env = dict(BASE, **BUS, HOME=str(scratch))
    command = ["systemd-run", "--user", "--scope", "--unit=" + unit, "--property=Delegate=cpu memory pids",
               "--", sys.executable, "-IB", __file__, "scope", unit]
    if streams:
        command.append("--streams")
    child = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        code = child.wait(timeout=360)
    except subprocess.TimeoutExpired:
        raise qa.QaRefusal("scope_timeout") from None
    finally:
        try:
            reap_launcher(child, unit)
        finally:
            check_absent(child, scratch, unit, env)
        for name in ("scope_failure", "inside_failure", "counts", "reaped", "bwrap", "facts"):
            if (scratch / name).is_file():
                print(name, (scratch / name).read_text().strip(), flush=True)
    require(code == 0 and all((scratch / f).is_file() for f in ("reaped", "bwrap", "facts")), "control_incomplete")
    facts = json.loads((scratch / "facts").read_text())
    children = facts["children"]
    for name in ("owner", "manifest", "moved", "ready", "counts", "facts", "reaped", "bwrap"):
        (scratch / name).unlink()
    scratch.rmdir()
    os.close(lock)
    # Check returned candidates after even the outer teardown has been witnessed.
    print("verified scratch removal", flush=True)
    if streams:
        require([row["case"] for row in children] ==
                ["first-opening", "second-opening", "no-stdin", "no-stderr"], "stream_schedule")
        failures = []
        for row, ambient in zip(children[:2], (False, True), strict=True):
            if not (row["accepted"] and row["reviewed"] and row["ambient"] is ambient
                    and row["frames"] == 6 and row["usage"] == 11 and not row["uncertain"]):
                failures.append(row["case"])
        for row in children[2:]:
            if not (row["exchanges"] == row["frames"] == 0 and row["exit"] == 6 and row["usage"] is None
                    and not row["accepted"] and not row["uncertain"]):
                failures.append(row["case"])
        require(not failures, "stream_mismatch " + " ".join(failures))
        return
    expected = ["first-opening", "fresh-opening", "fresh-reply", "first-reply", "first-summary",
                "reject", "second-opening", "second-reply", "second-summary", "hook", "lost", "early", "nonzero",
                "bind", "missing", "late"]
    require([row["case"] for row in children] == expected, "missing_directed_control")
    for row in children:
        rejected = ("reject", "hook", "lost", "early", "nonzero", "bind", "missing", "late")
        require(row["accepted"] == (row["case"] not in rejected)
                and row["uncertain"] == (row["case"] in ("early", "nonzero", "late")),
                "directed_terminal_" + row["case"])
    failures = [f'{row["case"]}-{row["seq"]}-usage' for row in facts["reentry"]
                if row["outputs"] != [2 for start in row["starts"] if start["exit"] == 0]]
    if not facts["old_answer"] or not facts["reconstructed"]["accepted"]:
        failures.append("frozen_reentry_answer")
    require(not failures, "reentry_mismatch " + " ".join(failures))
    require([len(row["starts"]) for row in facts["reentry"]] ==
            [1, 2, 1, 2, 1, 2, 1, 1, 1, 1, 1, 2, 1, 2, 1, 2, 1, 4], "reentry_start_counts")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] in ([], ["--streams"]):
        # Defer catchable interruption until owned cleanup has finished.
        interrupted = []
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, lambda number, frame: interrupted.append(number))
        run(bool(sys.argv[1:]))
        sys.exit(int(bool(interrupted)))
    stage = sys.argv[1]
    if stage == "scope" and len(sys.argv) >= 3 and sys.argv[3:] in ([], ["--streams"]):
        directory = Path.home()
        require(directory.resolve(strict=True) == directory and directory.name.startswith(sys.argv[2] + "-")
                and directory.stat().st_mode & 0o077 == 0 and directory.stat().st_uid == os.getuid()
                and json.loads((directory / "owner").read_text()) ==
                dict(pid=os.getppid(), unit=sys.argv[2], identity=identity(directory)), "scope_owner")
    elif stage == "inside" and SOURCE == ROOT and Path("/proc/1/comm").read_text().strip() == "bwrap":
        directory = CONTROL
    else:
        sys.exit(2)
    try:
        if stage == "inside":
            inside()
        else:
            scope(directory, sys.argv[2], bool(sys.argv[3:]))
    except Exception as exc:
        import traceback
        frames = traceback.extract_tb(exc.__traceback__)
        if exc.__context__ is not None:
            frames += traceback.extract_tb(exc.__context__.__traceback__)
        report(directory, stage + "_failure", {"type": type(exc).__name__,
               "locations": [f.lineno for f in frames if f.filename.startswith(str(SOURCE / "scripts")) or f.filename.endswith("/subthread_attempt.py")],
               "reason": str(exc) if isinstance(exc, qa.QaRefusal) else "failed"})
        sys.exit(1)
