"""Standalone daemon lock checks; no retired suite, provider or live runtime."""
from __future__ import annotations

import atexit
import errno
import fcntl
import json
import logging
import os
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import FrameType
from unittest.mock import patch

from runtime.daemon.lifetime_lock import acquire_daemon_lock

ROOT = Path(__file__).resolve().parents[1]


class DaemonHomeTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def test_first_creator(self) -> None:
        for creator in ("ensure", "token", "registry", "bootstrap", "start", "maintenance"):
            for mask in (0o002, 0o000, 0o022, 0o077):
                with self.subTest(creator=creator, mask=oct(mask)):
                    root = self.root / f"{creator}-{mask}"
                    root.mkdir()
                    env = {"HOME": str(root), "PATH": os.environ["PATH"], "TMPDIR": str(root)}
                    if mask != 0o022:
                        env["HAPPYRANCH_DAEMON_HOME"] = (
                            "" if mask == 0o077 else str(root / "parent" / "-home path") + "/./"
                        )
                    result = subprocess.run(
                        [sys.executable, "-B", "-c", """
import sys
from scripts.test_daemon_lock import observe_creation
observe_creation(sys.argv[1], int(sys.argv[2]))
""", creator, str(mask)], env=env, cwd=ROOT, capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_shell_before_log(self) -> None:
        stub = self.root / "uv"
        stub.write_text(f"#!{sys.executable}\n" + """
import os, stat, sys
from pathlib import Path
args = sys.argv[1:]
home = Path(os.environ["HAPPYRANCH_DAEMON_HOME"])
if args == ["--version"]:
    print("uv test")
elif args == ["run", "python", "--version"]:
    print("Python 3.14.4")
elif args[:3] == ["run", "python", "-c"]:
    if "daemon_bind_host" not in args[3]:
        os.execv(sys.executable, [sys.executable, "-B", *args[2:]])
    assert not (home / "daemon.log").exists()
    Path(os.environ["OBSERVED"]).write_text(oct(stat.S_IMODE(home.stat().st_mode)))
    if os.environ["FAIL_AT"] == "settings":
        sys.exit(1)
    print("127.0.0.1")
elif args[:4] == ["run", "python", "-m", "runtime.daemon"]:
    assert "--reader-guarded-start=online-team-move@3" in args
    assert os.path.samestat(os.fstat(1), (home / "daemon.log").stat())
    print("controlled child exit")
    sys.exit(1)
else:
    raise AssertionError(args)
""")
        stub.chmod(0o700)
        for stage, mask in (("settings", 0), ("child", 2)):
            with self.subTest(stage=stage):
                home = self.root / stage / "home path"
                observed = self.root / f"{stage}.mode"
                result = subprocess.run(
                    ["bash", "scripts/daemon.sh", "start"], cwd=ROOT, umask=mask,
                    env={"HOME": str(self.root), "PATH": f"{self.root}:{os.environ['PATH']}",
                         "OBSERVED": str(observed), "FAIL_AT": stage,
                         "HAPPYRANCH_DAEMON_HOME": str(home)},
                    capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(observed.read_text(), "0o700")
                self.assertEqual(stat.S_IMODE(home.parent.stat().st_mode), 0o777 & ~mask)
                if stage == "settings":
                    self.assertFalse((home / "daemon.log").exists())
                    self.assertIn("could not resolve daemon_bind_host", result.stderr)
                else:
                    self.assertIn("controlled child exit", (home / "daemon.log").read_text())
                    self.assertIn("daemon exited during startup", result.stderr)

    def test_existing_winner(self) -> None:
        from runtime.daemon import paths
        mkdir = os.mkdir
        for mode in (0o700, 0o755, 0o775, 0o777):
            home = self.root / str(mode)
            winner = []
            def race(path, *args, **kwargs):
                if Path(path) == home and not winner:
                    subprocess.run([sys.executable, "-B", "-c",
                                    "import os,sys; os.mkdir(sys.argv[1], int(sys.argv[2]))",
                                    str(home), str(mode)], check=True, umask=0, timeout=5)
                    winner.append(home.stat())
                return mkdir(path, *args, **kwargs)

            with patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(home)), \
                    patch("os.mkdir", race), patch("os.chmod") as chmod, patch("os.chown") as chown:
                for _ in range(2):
                    self.assertEqual(paths.ensure_daemon_home(), home)
                    self.assertTrue(os.path.samestat(winner[0], home.stat()))
                    self.assertEqual(stat.S_IMODE(home.stat().st_mode), mode)
                chmod.assert_not_called()
                chown.assert_not_called()


def observe_creation(creator: str, mask: int) -> None:
    """Fresh child only. Observe the successful mkdir before its caller can repair it."""
    os.umask(mask)
    from runtime.daemon import paths, runtimes
    from runtime.runtime import RuntimeDir
    home = Path(os.environ.get("HAPPYRANCH_DAEMON_HOME") or Path.home() / ".happyranch")
    assert paths.daemon_home() == home and not home.exists()
    first = []
    mkdir = os.mkdir

    def observe(path, mode=0o777, **kwargs):
        mkdir(path, mode, **kwargs)
        if Path(path) == home:
            first.append((mode, home.stat()))
            assert not list(home.iterdir())

    with patch("os.mkdir", observe):
        if creator == "ensure":
            paths.ensure_daemon_home()
        elif creator == "token":
            with patch("secrets.token_urlsafe", return_value="synthetic"):
                paths.ensure_token()
            before = paths.token_file().stat()
            assert stat.S_IMODE(before.st_mode) == 0o600
            paths.ensure_token()
            assert paths.token_file().stat() == before
        elif creator == "registry":
            assert runtimes.load().active is None and not home.exists()
            runtime = RuntimeDir.init(Path.home() / "other")
            runtimes.register(runtime.root)
            runtimes.activate(runtime.root)
            assert runtimes.load().active == runtime.root
        else:
            from runtime.daemon import __main__ as entry
            if creator == "bootstrap":
                # Stop after real provisioning and registration, before state construction.
                with patch("runtime.workflows.sequential_history.prepare_layout_references"), \
                        patch.object(entry.DaemonState, "from_runtime", side_effect=StopIteration):
                    try:
                        entry._build_state(None)
                    except StopIteration:
                        pass
                assert runtimes.load().active == home / "runtime"
                assert stat.S_IMODE((home / "runtime").stat().st_mode) == 0o777 & ~mask
            elif creator == "maintenance":
                assert entry.main(["--maintenance"]) == 1
                assert (home / "daemon.lock").is_file()
                assert not any((home / name).exists() for name in ("daemon.pid", "daemon.port", "daemon.token"))
            else:
                assert creator == "start"
                with patch("runtime.daemon.lifetime_lock.acquire_daemon_lock", side_effect=OSError) as lock:
                    assert entry.main([]) == 1
                    lock.assert_called_once_with(home)
                assert not list(home.iterdir())

    assert len(first) == 1
    requested, info = first[0]
    assert (requested, stat.S_IMODE(info.st_mode)) == (0o700, 0o700), (
        creator, oct(requested), oct(stat.S_IMODE(info.st_mode)))
    assert info.st_uid == os.getuid() and os.path.samestat(info, home.stat())
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    if home.parent != Path.home():
        assert stat.S_IMODE(home.parent.stat().st_mode) == 0o777 & ~mask
    assert os.umask(mask) == mask


def observe_lock(trace: Path) -> None:
    """Observe the actual contender, including the Python child of shell start."""
    home = Path(os.environ["HAPPYRANCH_DAEMON_HOME"])
    lock = home / "daemon.lock"
    forbidden = (str(home / "daemon.token"), str(home / "runtimes.yaml"))
    refusal: dict[str, object] = {}

    def observe_format(frame: FrameType, event: str, result: object) -> None:
        if event not in ("call", "return") or frame.f_code is not logging.Handler.format.__code__:
            return
        error = sys.exception()
        if not isinstance(error, OSError):
            return
        # Observe the caught error and unformatted record, then the result
        # of this same handler call. Leave the record and formatter alone.
        if event == "call":
            record = frame.f_locals["record"]
            message = record.getMessage()
            refusal.update(
                errno=error.errno, cause=getattr(error.__context__, "errno", None),
                path=str(error.filename), reason=error.strerror,
                startup=record.args == (error,) and message == f"daemon startup refused: {error}",
                maintenance="FAILED (operational-error)" in message,
            )
        else:
            sys.setprofile(None)
            refusal["closed"] = frame.f_locals["snapshot"] is None and result == "org_secret_diagnostic_unavailable"
            with trace.open("a") as stream:
                print(json.dumps(refusal), file=stream)

    def audit(event: str, args: tuple) -> None:
        if event == "fcntl.flock":
            fd, operation = args
            if operation == fcntl.LOCK_EX | fcntl.LOCK_NB and os.path.samestat(os.fstat(fd), lock.lstat()):
                # Start observing only at the real flock on the winner's inode.
                atexit.register(sys.setprofile, None)
                sys.setprofile(observe_format)
        elif event in ("sqlite3.connect", "socket.bind") or (event == "open" and args[0] in forbidden):
            trace.with_suffix(".effect").touch()

    sys.addaudithook(audit)


class DaemonLockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.env = {**os.environ, "HAPPYRANCH_DAEMON_HOME": str(self.home),
                    "HAPPYRANCH_DAEMON_PORT": "0"}

    def holder(self) -> subprocess.Popen:
        child = subprocess.Popen([sys.executable, "-B", "-c", """
import os, time
from pathlib import Path
from runtime.daemon.lifetime_lock import acquire_daemon_lock
held = acquire_daemon_lock(Path(os.environ['HAPPYRANCH_DAEMON_HOME']))
print('locked', flush=True)
time.sleep(30)
"""], cwd=ROOT, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.reap, child)
        self.assertEqual(child.stdout.readline().strip(), "locked")
        return child

    @staticmethod
    def reap(child: subprocess.Popen) -> None:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=3)

    def acquire(self):
        held = acquire_daemon_lock(self.home)
        self.addCleanup(os.close, held.fd)
        return held

    def assert_lock_refusal(self, command: list[str], pid: str | None, *, shell: bool = False) -> None:
        holder = self.holder()
        lock = self.home / "daemon.lock"
        original = lock.lstat()
        expected = {"daemon.lock": lock.read_bytes()}
        if pid is not None:
            expected.update({"daemon.pid": pid.encode(), "daemon.port": b"1234"})
            for name in ("daemon.pid", "daemon.port"):
                (self.home / name).write_bytes(expected[name])

        with tempfile.TemporaryDirectory() as directory:
            trace = Path(directory) / "refusal"
            (Path(directory) / "sitecustomize.py").write_text(
                "from pathlib import Path\n"
                "from scripts.test_daemon_lock import observe_lock\n"
                "observe_lock(Path(__file__).with_name('refusal'))\n"
            )
            env = {**self.env, "PYTHONPATH": os.pathsep.join((directory, str(ROOT)))}
            result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=15 if shell else 10)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, b"")
            diagnostic = result.stderr
            if shell:
                log = self.home / "daemon.log"
                diagnostic = log.read_bytes()
                notice = f"daemon exited during startup — see {log}\n".encode()
                self.assertEqual(result.stderr, notice + b"".join(diagnostic.splitlines(keepends=True)[-20:]))
            self.assertRegex(diagnostic, rb"\A(?:org_secret_diagnostic_unavailable\n)+\Z")

            self.assertTrue(trace.exists(), "missing held-lock refusal")
            refusal = json.loads(trace.read_text())
            self.assertIn(refusal["errno"], (errno.EACCES, errno.EAGAIN))
            self.assertEqual(refusal["cause"], refusal["errno"])
            self.assertEqual(refusal["path"], str(lock))
            self.assertEqual(refusal["reason"], "another daemon is already running on this runtime; "
                             f"daemon.pid={pid if pid is not None else 'unreadable'}")
            self.assertTrue(refusal["startup" if pid is not None else "maintenance"])
            self.assertTrue(refusal["closed"])
            self.assertFalse(trace.with_suffix(".effect").exists())

        self.assertIsNone(holder.poll())
        self.assertTrue(os.path.samestat(original, lock.lstat()))
        with lock.open() as stream, self.assertRaises(BlockingIOError):
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        names = set(expected) | ({"daemon.log"} if shell else set())
        self.assertEqual({p.name for p in self.home.iterdir()}, names)
        for name, content in expected.items():
            self.assertEqual((self.home / name).read_bytes(), content)

    def test_second_main_refuses_before_any_startup_effect(self) -> None:
        self.assert_lock_refusal([sys.executable, "-B", "-c", """
from pathlib import Path
from unittest.mock import patch
import runtime.daemon.__main__ as entry
def build(settings, *, lock_proof=None):
    (entry.paths.daemon_home() / 'build-reached').touch()
    raise AssertionError('startup reached before refusal')
with patch.object(entry, '_build_state', build):
    raise SystemExit(entry.main([]))
"""], "12345")

    def test_lock_released_after_holder_sigkill(self) -> None:
        child = self.holder()
        with self.assertRaises(OSError):
            acquire_daemon_lock(self.home)
        child.kill()
        child.wait(timeout=3)
        self.assertEqual(child.returncode, -signal.SIGKILL)
        held = self.acquire()
        self.assertFalse(os.get_inheritable(held.fd))

    def test_transition_proof_matrix(self) -> None:
        alive = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(self.reap, alive)
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait(timeout=3)
        cases = {"missing": None, "garbage": "nonsense", "zero": "0", "negative": "-1",
                 "own": str(os.getpid()), "alive": str(alive.pid), "dead": str(dead.pid),
                 "oversized": "1" * 65}
        for source in ("daemon.pid", "daemon.lock.pid"):
            for name, content in cases.items():
                with self.subTest(source=source, case=name), tempfile.TemporaryDirectory() as temp:
                    home = Path(temp)
                    if content is not None:
                        (home / source).write_text(content)
                    held = acquire_daemon_lock(home)
                    try:
                        self.assertEqual(held.proof.proven, name == "dead")
                        self.assertTrue(held.proof.transition_boot)
                        self.assertEqual(bool((home / "daemon.lock").read_bytes()), name == "dead")
                        if name == "own":
                            self.assertEqual(held.proof.reason, "previous_pid_is_self")
                        elif name == "alive":
                            # An unrelated process reusing the saved PID is still alive evidence.
                            self.assertEqual(held.proof.reason, "previous_pid_alive")
                    finally:
                        os.close(held.fd)

    def test_current_pid_refusal_never_falls_back_to_dead_sidecar(self) -> None:
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait(timeout=3)
        (self.home / "daemon.lock.pid").write_text(str(dead.pid))
        pid_path = self.home / "daemon.pid"
        for content in ("garbage", str(os.getpid())):
            with self.subTest(content=content):
                pid_path.write_text(content)
                held = acquire_daemon_lock(self.home)
                try:
                    self.assertFalse(held.proof.proven)
                    self.assertEqual((self.home / "daemon.lock").read_bytes(), b"")
                finally:
                    os.close(held.fd)
        pid_path.unlink()
        pid_path.symlink_to(self.home / "absent")
        held = self.acquire()
        self.assertFalse(held.proof.proven)
        self.assertEqual((self.home / "daemon.lock").read_bytes(), b"")

    def test_unsafe_or_ambiguous_sidecar_never_proves_transition(self) -> None:
        from runtime.daemon import lifetime_lock as locks
        sidecar = self.home / "daemon.lock.pid"
        sidecar.write_text("12345")
        with patch.object(locks.os, "kill", side_effect=PermissionError("synthetic EPERM")):
            held = acquire_daemon_lock(self.home)
        self.assertFalse(held.proof.proven)
        self.assertEqual(held.proof.reason, "previous_pid_probe_ambiguous")
        os.close(held.fd)
        sidecar.unlink()
        sidecar.symlink_to(self.home / "absent")
        held = self.acquire()
        self.assertFalse(held.proof.proven)
        self.assertEqual((self.home / "daemon.lock").read_bytes(), b"")

    def test_unreadable_and_ambiguous_pid_fail_closed(self) -> None:
        from runtime.daemon import lifetime_lock as locks
        real_open = os.open
        def unreadable(path, *args, **kwargs):
            if Path(path) == self.home / "daemon.pid":
                raise PermissionError("synthetic read refusal")
            return real_open(path, *args, **kwargs)
        (self.home / "daemon.pid").write_text("12345")
        with patch.object(locks.os, "open", side_effect=unreadable):
            held = acquire_daemon_lock(self.home)
        self.assertFalse(held.proof.proven)
        os.close(held.fd)
        with patch.object(locks.os, "kill", side_effect=PermissionError("synthetic EPERM")):
            held = acquire_daemon_lock(self.home)
        self.assertFalse(held.proof.proven)
        os.close(held.fd)

    def test_marker_never_launders_unproven_transition(self) -> None:
        for _ in range(2):
            held = acquire_daemon_lock(self.home)
            self.assertFalse(held.proof.proven)
            self.assertTrue(held.proof.transition_boot)
            os.close(held.fd)
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait(timeout=3)
        (self.home / "daemon.pid").write_text(str(child.pid))
        held = acquire_daemon_lock(self.home)
        self.assertTrue(held.proof.proven)
        os.close(held.fd)
        (self.home / "daemon.pid").unlink()
        held = self.acquire()
        self.assertTrue(held.proof.proven)
        self.assertFalse(held.proof.transition_boot)

    def test_lock_refuses_symlink_and_has_owner_only_permissions(self) -> None:
        target = self.home / "target"
        target.write_text("unchanged")
        lock = self.home / "daemon.lock"
        lock.symlink_to(target)
        with self.assertRaises(OSError):
            acquire_daemon_lock(self.home)
        self.assertEqual(target.read_text(), "unchanged")
        lock.unlink()
        held = self.acquire()
        self.assertEqual(stat.S_IMODE(os.fstat(held.fd).st_mode), 0o600)

    def test_real_main_holds_lock_before_build_and_through_error_tail(self) -> None:
        result = subprocess.run([sys.executable, "-B", "-c", """
import fcntl, os
from unittest.mock import patch
import runtime.daemon.__main__ as entry
def competing_acquire():
    fd = os.open(entry.paths.daemon_home() / 'daemon.lock', os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        raise AssertionError('main did not retain the lifetime lock')
    finally:
        os.close(fd)
def build(settings, *, lock_proof=None):
    assert lock_proof is not None, 'main dropped the acquired lock proof'
    assert lock_proof.proven is False and lock_proof.transition_boot is True
    competing_acquire()
    assert not entry.paths.pid_file().exists()
    assert not entry.paths.port_file().exists()
    raise SystemExit(73)
with patch.object(entry, '_build_state', build):
    try:
        entry.main([])
    except SystemExit as exc:
        assert exc.code == 73
        competing_acquire()
    else:
        raise AssertionError('build seam not reached')
print('ordering and error-tail lock observed')
"""], cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ordering and error-tail lock observed", result.stdout)

    def test_cleanup_helper_skips_daemon_lock(self) -> None:
        self.holder()
        result = subprocess.run([sys.executable, "-B", "-m", "runtime.daemon",
                                 "--cleanup-helper", "disk-sweep", "--help"],
                                cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--dry-run", result.stdout)
        self.assertFalse((self.home / "auth_token").exists())

    def test_maintenance_refuses_held_lock_without_pid(self) -> None:
        self.assert_lock_refusal([sys.executable, "-B", "-c", """
from unittest.mock import patch
import runtime.daemon.__main__ as entry
def registry():
    (entry.paths.daemon_home() / 'registry-reached').touch()
    raise AssertionError('offline DB preflight reached under another holder')
with patch.object(entry.runtimes, 'load', registry):
    raise SystemExit(entry.main(['--maintenance']))
"""], None)

    def test_shell_start_preserves_pid_and_reports_lock_refusal(self) -> None:
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait(timeout=3)
        self.assert_lock_refusal(["bash", "scripts/daemon.sh", "start"], str(dead.pid), shell=True)

    def test_shell_does_not_report_competing_daemon_ready(self) -> None:
        self.holder()
        bindir = self.home / "bin"
        bindir.mkdir()
        uv = bindir / "uv"
        uv.write_text(f"#!{sys.executable}\n" + """
import os, sys, time
from pathlib import Path
args = sys.argv[1:]
if args == ['--version']:
    print('uv test fixture')
elif args == ['run', 'python', '--version']:
    print('Python 3.13.15')
elif args[:3] == ['run', 'python', '-c']:
    if "daemon_bind_host" not in args[3]:
        os.execv(sys.executable, [sys.executable, "-B", *args[2:]])
    print('127.0.0.1')
else:
    home = Path(os.environ['HAPPYRANCH_DAEMON_HOME'])
    (home / 'daemon.pid').write_text(os.environ['COMPETING_PID'])
    (home / 'daemon.port').write_text('1234')
    print('another daemon is already running on this runtime', file=sys.stderr, flush=True)
    time.sleep(1)
    sys.exit(1)
""")
        uv.chmod(0o700)
        curl = bindir / "curl"
        curl.write_text("#!/bin/sh\nexit 0\n")
        curl.chmod(0o700)
        result = subprocess.run(["bash", "scripts/daemon.sh", "start"], cwd=ROOT,
                                env={**self.env, "PATH": f"{bindir}:{os.environ['PATH']}",
                                     "COMPETING_PID": str(os.getpid())},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("another daemon is already running", result.stderr)
        self.assertNotIn("daemon started", result.stdout)


if __name__ == "__main__":
    unittest.main()
