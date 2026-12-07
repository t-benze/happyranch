"""Old-code crash/unfinished-session -> current-code admission and useful work.

All writers are ordinary daemon/CLI processes in a separate synthetic runtime.
The baseline's exact provider/witness prefixes are never extended by this case.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parent))
from oracles import require
from owned import Owned, identity
from reporting import scrub

if TYPE_CHECKING:
    from controller import Controller

VARIANT = "Upgrade.restart"


def older_ref(source: Path, override: str | None = None) -> tuple[str, str]:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=source, text=True,
                                       stderr=subprocess.PIPE, timeout=5).strip()

    head = git("rev-parse", "HEAD")
    if override is not None:
        try:
            selected = git("rev-parse", "--verify", "--end-of-options", override + "^{commit}")
        except subprocess.CalledProcessError as exc:
            raise RuntimeError("Upgrade older-ref override does not resolve to a commit") from exc
        require(selected != head, "Upgrade older ref must differ from HEAD")
        return selected, "explicit"
    for tag in git("tag", "--merged", "HEAD", "--sort=-creatordate").splitlines():
        if re.fullmatch(r"v?\d+\.\d+\.\d+(?:[-+].*)?", tag):
            selected = git("rev-parse", tag + "^{commit}")
            if selected != head:
                return selected, "release-tag:" + tag
    cutoff = int(git("show", "-s", "--format=%ct", "HEAD")) - 24 * 60 * 60
    try:
        history = git("log", "--first-parent", "--format=%H %ct", "origin/main")
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("Upgrade older main history unavailable: fetch history or set --upgrade-ref / E2E_UPGRADE_REF") from exc
    for line in history.splitlines():
        selected, timestamp = line.split()
        if selected != head and int(timestamp) <= cutoff:
            return selected, "main-first-parent-at-least-24h"
    raise RuntimeError("No upgrade older ref resolves: fetch history/tags or set --upgrade-ref / E2E_UPGRADE_REF")


def prepare(source: Path, root: Path, python: str, env: dict,
            command: Callable, override: str | None = None) -> dict:
    """Use the launcher's owned commands, locked installs and absolute clock."""
    revision, selection = older_ref(source, override)
    old = root / "older-source"
    old.mkdir(mode=0o700)
    archive = root / "older-source.tar"
    command("upgrade-archive", ["git", "archive", "--format=tar", "--output", str(archive), revision], env)
    with tarfile.open(archive) as tree:
        tree.extractall(old, filter="data")
    archive.unlink()
    same_python = all((old / name).read_bytes() == (source / name).read_bytes()
                      for name in ("uv.lock", "pyproject.toml"))
    same_web = all((old / name).read_bytes() == (source / name).read_bytes()
                   for name in ("web/package-lock.json", "web/package.json", ".nvmrc"))
    old_venv = root / ("venv" if same_python else "older-venv")
    old_env = dict(env, UV_PROJECT_ENVIRONMENT=str(old_venv))
    if not same_python:
        command("upgrade-dependencies", [shutil.which("uv"), "sync", "--frozen", "--python", python], old_env, old)
    old_web = source / "web/dist" if same_web else old / "web/dist"
    if not same_web:
        command("upgrade-web-dependencies", [shutil.which("npm"), "ci", "--cache", str(root / "cache/npm")], old_env, old / "web")
        command("upgrade-web-build", [shutil.which("npm"), "run", "build"], old_env, old / "web")
    row = dict(old_sha=revision, selection=selection, old_source=str(old),
               old_venv=str(old_venv), old_web=str(old_web),
               reused_python=same_python, reused_web=same_web)
    (root / "upgrade-build.json").write_text(json.dumps(row))
    return row


def exercise(c: Controller) -> None:
    """Run under the ordinary baseline controller/JUnit and its existing end."""
    root = c.root / "u"
    end = c.effective_end()
    require(end - time.monotonic() > 20, "Upgrade requires room for owned cleanup")
    with (c.root / "raw/upgrade.txt").open("w") as log:
        result = subprocess.run([c.python, "-I", str(c.source / "e2e/upgrade.py"),
                                 "--root", str(root), "--source", str(c.source),
                                 "--sha", c.revision, "--deadline", str(end - 20)],
                                cwd=c.root, env=c.env, stdout=log, stderr=subprocess.STDOUT,
                                timeout=c.remaining(end - time.monotonic()))
    outcome = json.loads((root / "result.json").read_text())
    c.secrets.update(json.loads((c.root / "known-tokens.json").read_text()))
    c.report.outputs["product", VARIANT] = json.dumps(outcome)
    require(result.returncode == 0 and outcome["status"] == "PASS", "Upgrade restart failed", outcome)
    c.mark(VARIANT)


def signal_exact(pid: int, start: str, root: Path, sig: int) -> None:
    require(identity(pid) == start and f"E2E_ROOT={root}".encode() in
            Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"), "Upgrade exact private process owner")
    descriptor = os.pidfd_open(pid)
    try:
        require(identity(pid) == start, "Upgrade generation before signal")
        signal.pidfd_send_signal(descriptor, sig)
    finally:
        os.close(descriptor)


def current_boot(c: Controller, owner: Owned) -> dict:
    """Start new code on the same files; health AND all orgs share one 60s end."""
    from e07 import register_owned

    entered = time.monotonic()
    end = min(c.effective_end(), entered + 60)
    program = f"import sys,runpy;sys.path.insert(0,{str(c.source)!r});runpy.run_module('runtime.daemon',run_name='__main__')"
    c.daemon = owner.popen([c.python, "-I", "-c", program], cwd=c.root, env=c.env,
                                stdout=c.daemon_log, stderr=subprocess.STDOUT, start_new_session=True)
    register_owned(c, [c.daemon.pid])
    c.boots.append(dict(pid=c.daemon.pid, start=identity(c.daemon.pid), entered=entered))

    def ready() -> dict | None:
        require(c.daemon.poll() is None, "Upgrade new daemon died during admission")
        c.discover_daemon(c.boots[-1])
        home = c.root / "daemon"
        if not all((home / ("daemon." + name)).exists() for name in ("pid", "port", "token")):
            return None
        if int((home / "daemon.pid").read_text()) != c.daemon.pid:
            return None
        c.port = int((home / "daemon.port").read_text())
        c.token = (home / "daemon.token").read_text().strip()
        c.remember_thread_secrets([c.token])
        try:
            status, health = c.api("GET", "/api/v1/health")
            if status != 200 or health.get("status") != "ok":
                return None
            host = health.get("host_sessions") or {}
            if not (host.get("wired") is True and host["backend"]["healthy"] is True
                    and host["admission"]["shutdown"] is False
                    and host["residue"]["admission_blocked"] is False
                    and host["residue"]["survivors_count"] == 0):
                return None
            status, body = c.api("GET", "/api/v1/orgs")
            if status != 200:
                return None
            orgs = body["orgs"]
            if {row["slug"] for row in orgs} != {"alpha", "beta"}:
                return None
            # Listing alone can include an errored org: read each loaded org too.
            for org in ("alpha", "beta"):
                status, _ = c.api("GET", f"/api/v1/orgs/{org}/tasks?limit=1")
                if status != 200:
                    return None
            return dict(orgs=sorted(row["slug"] for row in orgs), seconds=time.monotonic() - entered)
        except (ConnectionError, OSError):
            return None

    with c.bounded(end):
        result = c.poll(ready, "Upgrade all orgs loaded and admission open within 60s", cap=60)
    require(result["seconds"] < 60, "Upgrade admission exceeded 60s", result)
    c.relay.upstream = c.port
    token = c.root / "client/daemon.token"
    token.write_text(c.token)
    token.chmod(0o600)
    return result


def scenario(c: Controller, owners: list[Owned], build: dict, source: Path, revision: str) -> dict:
    from threads import compose, frame, release, reply, start

    owner = owners[-1]
    # Controller.cli owns subprocess.run's direct-child statuses. Exclude the
    # whole synchronous bootstrap from the local subreaper, then register the
    # long-lived Popen with its exclusive consuming owner before observing.
    with owner.lock:
        try:
            c.bootstrap()
        finally:
            if c.daemon is not None:
                owner.add(c.daemon.pid)
                owner.direct[c.daemon.pid] = identity(c.daemon.pid)
                owner.processes.append(c.daemon)
    # Public init registered root/runtime. Reboot old code before any session so
    # its cleanup store owns that same runtime. Live-daemon swap is excluded
    # from this upgrade scenario by design and tracked separately in #2062.
    with owner.lock:
        try:
            c.restart_owned_daemon()
        finally:
            if c.daemon is not None and c.daemon not in owner.processes:
                owner.add(c.daemon.pid)
                owner.direct[c.daemon.pid] = identity(c.daemon.pid)
                owner.processes.append(c.daemon)
    task = c.create("alpha", "UPGRADE_UNFINISHED_OLD_SESSION")
    provider = c.start("alpha", task, "case_manager")
    # Leave the session live and unpaused for normal startup recovery.
    # Paused-root crash recovery is a known product bug tracked in #2064.
    owner.sample()
    require(owner.pids.get(provider["pid"]) == provider["pid_start"], "Upgrade old provider owned before crash")
    signal_exact(c.daemon.pid, identity(c.daemon.pid), c.root, signal.SIGKILL)
    require(c.daemon.wait(timeout=c.remaining(5)) == -signal.SIGKILL, "Upgrade old daemon crash-stop")
    cleanup = owner.cleanup()
    require(cleanup["ok"] is True, "Upgrade old native process cleanup", cleanup)
    old_task, = c.stores["alpha"].query("SELECT * FROM tasks WHERE id=?", (task,))
    require(old_task["status"] == "in_progress" and old_task["current_session_id"] == provider["session"]
            and not c.stores["alpha"].query("SELECT * FROM task_results WHERE task_id=?", (task,))
            and identity(provider["pid"]) != provider["pid_start"],
            "Upgrade persisted unfinished old session with its process gone")
    for connection, stream in c.peer_connections:
        stream.close()
        connection.close()
    c.peer_connections.clear()
    c.holds.clear()
    owner = Owned(c.root)
    owners.append(owner)
    # No process from the old dependency environment survives the switch.
    (c.root / "venv").unlink()
    (c.root / "venv").symlink_to(c.root.parent / "venv", target_is_directory=True)
    c.source, c.revision = source, revision
    c.env["HAPPYRANCH_WEB_DIST"] = str(source / "web/dist")
    c.wrappers()
    admission = current_boot(c, owner)
    task = c.create("alpha", "UPGRADE_NEW_TASK")
    provider = c.start("alpha", task, "case_manager")
    payload = dict(status="completed", confidence=90, summary="UPGRADE_NEW_TASK_DONE",
                   decision=dict(action="done", summary="UPGRADE_NEW_TASK_DONE"))
    completion = c.provider_cli(provider, "jobs-final", payload=payload)
    c.stores["alpha"].result(completion["payload"])
    c.release(provider)
    c.finish("alpha", task)
    c.threads_active = True
    c.relay.capture_e05 = True
    with owner.lock:
        opening = compose(c, "UPGRADE_NEW_THREAD", "case_manager", "UPGRADE_OPENING")
    thread = opening["response"]["thread_id"]
    responder = start(c, thread, {"case_manager"})
    reply(c, responder, "UPGRADE_REPLY_DONE", seq=2)
    release(c, responder)
    c.poll(lambda: [row["status"] for row in frame(c)["thread_invocations"]
                   if row["thread_id"] == thread] == ["consumed"], "Upgrade exact thread invocation consumed")
    messages = c.get(f"/api/v1/orgs/alpha/threads/{thread}/messages")["messages"]
    require([(row["seq"], row["body_markdown"]) for row in messages]
            == [(1, "UPGRADE_OPENING"), (2, "UPGRADE_REPLY_DONE")], "Upgrade public persisted reply", messages)
    durable = c.stores["alpha"].query("SELECT seq, body_markdown FROM thread_messages WHERE thread_id=? ORDER BY seq", (thread,))
    require(durable == [dict(seq=1, body_markdown="UPGRADE_OPENING"), dict(seq=2, body_markdown="UPGRADE_REPLY_DONE")],
            "Upgrade independent durable reply", durable)
    return dict(old_sha=build["old_sha"], new_sha=revision, selection=build["selection"],
                reused_python=build["reused_python"], reused_web=build["reused_web"],
                unfinished_session=True, admission=admission, task=task, thread=thread,
                task_summary="UPGRADE_NEW_TASK_DONE", reply="UPGRADE_REPLY_DONE")


def main() -> int:
    from controller import Controller

    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--deadline", type=float, required=True)
    args = parser.parse_args()
    root = args.root
    root.mkdir(mode=0o700)
    for name in ("home", "config", "cache", "data", "tmp", "daemon", "client", "coord", "bin", "witness", "raw"):
        (root / name).mkdir(mode=0o700)
    build = json.loads((root.parent / "upgrade-build.json").read_text())
    (root / "venv").symlink_to(build["old_venv"], target_is_directory=True)
    (root / "known-tokens.json").write_text("[]")
    def interrupted(signum: int, _frame: object) -> None:
        raise TimeoutError(f"Upgrade signal/deadline {signum}")
    for sig in (signal.SIGALRM, signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, interrupted)
    env = dict(os.environ, HOME=str(root / "home"), XDG_CONFIG_HOME=str(root / "config"),
               XDG_CACHE_HOME=str(root / "cache"), XDG_DATA_HOME=str(root / "data"),
               TMPDIR=str(root / "tmp"), TMP=str(root / "tmp"), TEMP=str(root / "tmp"),
               E2E_ROOT=str(root), HAPPYRANCH_DAEMON_HOME=str(root / "daemon"),
               HAPPYRANCH_DAEMON_PORT="0", HAPPYRANCH_WEB_DIST=build["old_web"])
    owners = [Owned(root)]
    c = None
    outcome = dict(status="FAIL", old_sha=build["old_sha"], new_sha=args.sha)
    try:
        c = Controller(argparse.Namespace(root=root, source=Path(build["old_source"]),
                                         sha=build["old_sha"], exercise="upgrade", deadline=args.deadline))
        c.env.update(env)
        outcome.update(scenario(c, owners, build, args.source, args.sha), status="PASS")
    except BaseException as exc:
        outcome["error"] = c.sanitize(str(exc)) if c else type(exc).__name__
    finally:
        signal.setitimer(signal.ITIMER_REAL, max(.001, args.deadline + 18 - time.monotonic()))
        try:
            if c:
                c.close()
                if c.failures:
                    raise RuntimeError("Upgrade controller finalization failed")
        except BaseException as exc:
            outcome.update(status="FAIL", cleanup_error=c.sanitize(str(exc)) if c else type(exc).__name__)
        finally:
            try:
                cleanup = owners[-1].cleanup() if not owners[-1].stop.is_set() else dict(ok=True)
                require(cleanup["ok"] is True, "Upgrade final native cleanup", cleanup)
                outcome["cleanup"] = True
            except BaseException as exc:
                outcome.update(status="FAIL", cleanup_error=c.sanitize(str(exc)) if c else type(exc).__name__)
            signal.setitimer(signal.ITIMER_REAL, 0)
            tokens = set(json.loads((root / "known-tokens.json").read_text()))
            parent_tokens = root.parent / "known-tokens.json"
            parent_tokens.write_text(json.dumps(sorted(tokens | set(json.loads(parent_tokens.read_text())))))
            for path in (root / "raw").glob("*.txt"):
                (root.parent / "raw" / ("upgrade-" + path.name)).write_text(scrub(path.read_text(errors="replace"), tokens))
            ports = root / "ports.json"
            if ports.exists():
                parent_ports = root.parent / "ports.json"
                parent_ports.write_text(json.dumps(sorted(set(json.loads(parent_ports.read_text()) + json.loads(ports.read_text())))))
            (root / "result.json").write_text(scrub(json.dumps(outcome), tokens))
    return 0 if outcome["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
