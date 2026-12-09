#!/usr/bin/env python3
"""Extract and launch a committed Linux package on a task-private GTK display.

Finite launch smoke only. No daemon, uploads, provider, system installation or
product assertions. See docs/operations/qa-venues/linux-deb-venue.md.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from typing import Any
import urllib.request


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def wait_for(predicate: Callable[[], bool], children: list[subprocess.Popen[bytes]],
             seconds: float, message: str) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        require(all(child.poll() is None for child in children),
                message + ': an owned process exited')
        if predicate():
            return
        time.sleep(0.1)
    raise RuntimeError(message)


def read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def group_members(group: int) -> list[int]:
    result = []
    for path in Path('/proc').glob('[0-9]*/stat'):
        try:
            fields = path.read_text().rpartition(') ')[2].split()
            if int(fields[2]) == group and int(fields[3]) == group and fields[0] != 'Z':
                result.append(int(path.parent.name))
        except (FileNotFoundError, ProcessLookupError):
            continue
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--deb', required=True, type=Path)
    parser.add_argument('--expected-sha', required=True)
    parser.add_argument('--expected-deb-sha256', help='Required when reusing a package built before the QA-only head')
    parser.add_argument('--evidence-dir', required=True, type=Path)
    args = parser.parse_args()
    task_tmp = Path(os.environ['TMPDIR']).resolve(strict=True)
    require(task_tmp.name.startswith('TASK-'), 'TMPDIR must be a task-bound root')
    require(args.evidence_dir.is_absolute(), 'evidence directory must be absolute')
    args.evidence_dir.mkdir(parents=True, exist_ok=False)
    result = {'status': 'not-run', 'source_sha': args.expected_sha,
              'scope': 'offline installed app launch and Broadway wire-state only',
              'commands': [], 'teardown': []}
    evidence = args.evidence_dir
    children = []
    logs = []
    short = None

    def run(argv: list[str], env: dict[str, str] | None = None) -> str:
        completed = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=30)
        result['commands'].append({'argv': list(map(str, argv)), 'exit_code': completed.returncode})
        require(completed.returncode == 0, 'command failed: ' + str(argv[0]))
        return completed.stdout

    def launch(argv: list[str], name: str, env: dict[str, str]) -> subprocess.Popen[bytes]:
        log = (venue / (name + '.log')).open('wb')
        logs.append((name, log))
        child = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=log, start_new_session=True)
        children.append(child)
        result['commands'].append({'argv': list(map(str, argv)), 'pid': child.pid})
        return child

    venue = Path(tempfile.mkdtemp(prefix='linux-deb-', dir=task_tmp))
    result['scratch'] = str(venue)
    try:
        for tool in ('dpkg-deb', 'broadwayd', 'dbus-daemon', 'gdbus', 'node'):
            require(shutil.which(tool), 'missing prerequisite: ' + tool)
        with args.deb.open('rb') as package:
            result['deb_sha256'] = hashlib.file_digest(package, 'sha256').hexdigest()
        repo = Path(__file__).resolve().parents[2]
        result['qa_source_sha'] = run(['git', '-C', str(repo), 'rev-parse', 'HEAD']).strip()
        require(result['qa_source_sha'] == args.expected_sha or bool(args.expected_deb_sha256),
                'reused package requires its recorded build SHA and expected .deb digest')
        if args.expected_deb_sha256:
            require(result['deb_sha256'] == args.expected_deb_sha256, 'package SHA-256 mismatch')
        result['dependencies'] = run(['dpkg-deb', '-f', str(args.deb), 'Depends']).strip()
        root = venue / 'install'
        run(['dpkg-deb', '-x', str(args.deb), str(root)])
        prefix = root / 'opt/happyranch-desktop'
        info = read_json(prefix / 'build-info.json')
        require(info.get('source_sha') == args.expected_sha, 'package source SHA mismatch')
        result['package_build_sha'] = info.get('source_sha')
        runpy.run_path(str(repo / 'packaging/linux/desktop/connection_contract.py'))['Assets'](
            prefix / 'web/dist')
        result['manifest'] = 'trusted source Assets reader accepted extracted web/dist'
        for name in ('home', 'config', 'data', 'cache', 'tmp'):
            (venue / name).mkdir(mode=0o700)
        # Only sockets live outside task TMPDIR: avoid the Unix pathname limit.
        short = Path(tempfile.mkdtemp(prefix='hr-' + task_tmp.name + '-', dir='/tmp'))
        short.chmod(0o700)
        home = venue / 'data/happyranch'
        home.mkdir(mode=0o700)
        selection = venue / 'config/happyranch'
        selection.mkdir(mode=0o700)
        (selection / 'startup-selection').write_text('remote:unsaved\n')
        env = {'PATH': os.environ['PATH'], 'HOME': str(venue / 'home'),
               'TMPDIR': str(venue / 'tmp'), 'TMP': str(venue / 'tmp'),
               'TEMP': str(venue / 'tmp'), 'LANG': 'C.UTF-8',
               'XDG_CONFIG_HOME': str(venue / 'config'), 'XDG_DATA_HOME': str(venue / 'data'),
               'XDG_CACHE_HOME': str(venue / 'cache'), 'XDG_RUNTIME_DIR': str(short),
               'GSETTINGS_BACKEND': 'memory', 'NO_AT_BRIDGE': '1',
               'GDK_BACKEND': 'broadway', 'LIBGL_ALWAYS_SOFTWARE': '1'}
        env['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=' + str(short / 'bus')
        bus = launch(['dbus-daemon', '--session', '--nofork', '--nopidfile',
                      '--address=' + env['DBUS_SESSION_BUS_ADDRESS']], 'bus', env)
        wait_for(lambda: (short / 'bus').exists(), [bus], 5, 'private bus unavailable')
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            port = reserve.getsockname()[1]
        # A unique display number also isolates abstract Broadway sockets.
        display = ':' + str(os.getpid())
        env['BROADWAY_DISPLAY'] = display
        launch(['broadwayd', '--address', '127.0.0.1', '--port', str(port),
                display], 'broadway', env)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def display_ready() -> bool:
            try:
                with opener.open(f'http://127.0.0.1:{port}/', timeout=0.2) as response:
                    return response.status == 200
            except OSError:
                return False

        wait_for(display_ready, children, 5, 'private Broadway HTTP unavailable')
        state = venue / 'display-state.json'
        launch(['node', str(Path(__file__).with_name('broadway_state.mjs')),
                f'ws://127.0.0.1:{port}/socket', str(state)], 'observer', env)
        wait_for(lambda: read_json(state).get('connected'), children, 5,
                 'Broadway observer did not connect')
        app = launch([str(prefix / 'bin/happyranch-app'), '--daemon-home', str(home)], 'app', env)

        def painted() -> bool:
            snapshot = read_json(state)
            require(not snapshot.get('error'), 'Broadway protocol: ' + str(snapshot.get('error')))
            return any(s['visible'] and not s['temporary'] and s['paint_buffers'] > 0
                       and s['width'] > 0 and s['height'] > 0
                       for s in snapshot.get('surfaces', []))

        wait_for(painted, children, 45, 'installed app has no visible painted native surface')
        # Require exported GTK application state owned by this exact installed process.
        app_id = 'org.happyranch.Desktop.h' + hashlib.sha256(os.fsencode(home)).hexdigest()[:24]
        owner = run(['gdbus', 'call', '--session', '--dest', 'org.freedesktop.DBus',
                     '--object-path', '/org/freedesktop/DBus', '--method',
                     'org.freedesktop.DBus.GetConnectionUnixProcessID', app_id], env)
        require(owner.strip() == f'(uint32 {app.pid},)', 'GTK bus owner differs from installed app')
        object_path = '/' + app_id.replace('.', '/')
        actions = run(['gdbus', 'call', '--session', '--dest', app_id,
                       '--object-path', object_path, '--method', 'org.gtk.Actions.DescribeAll'], env)
        require("'quit'" in actions, 'installed GTK app quit action is absent')
        (evidence / 'gtk-actions.txt').write_text(actions)
        shutil.copyfile(state, evidence / 'display-state.json')
        result['app_pid'] = app.pid
        result['gtk_bus_owner'] = owner.strip()
        result['private_display'] = {'backend': 'broadway', 'display': display, 'loopback_port': port}
        result['daemon_started'] = any((home / name).exists() for name in ('daemon.pid', 'daemon.port'))
        require(not result['daemon_started'], 'offline launch unexpectedly started a daemon')
        result['status'] = 'launched'
        print('SMOKE LAUNCHED: installed GTK owner, visible painted Broadway surface; offline, no daemon')
    except Exception as exc:
        result['status'] = 'failed'
        result['error'] = str(exc)
        print('SMOKE FAILED: ' + str(exc))
    finally:
        # Finite harness teardown, not a product Quit/shutdown acceptance claim.
        for child in reversed(children):
            members = group_members(child.pid)
            if members:
                os.killpg(child.pid, signal.SIGTERM)
            deadline = time.monotonic() + 10
            while group_members(child.pid) and time.monotonic() < deadline:
                time.sleep(0.1)
            forced = bool(group_members(child.pid))
            if forced:
                os.killpg(child.pid, signal.SIGKILL)
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            remaining = group_members(child.pid)
            result['teardown'].append({'pid': child.pid, 'exit_code': child.poll(),
                                       'forced': forced, 'remaining_group_members': remaining})
            if remaining:
                result['status'] = 'failed'
        for name, stream in logs:
            stream.close()
            path = venue / (name + '.log')
            size = path.stat().st_size
            with path.open('rb') as source:
                digest = hashlib.file_digest(source, 'sha256').hexdigest()
                source.seek(0)
                excerpt = source.read(32768)
                if size > 32768:
                    source.seek(max(32768, size - 32768))
                    excerpt += source.read(32768)
            (evidence / (name + '.excerpt.txt')).write_bytes(excerpt)
            result[name + '_stream'] = {'bytes': size, 'sha256': digest}
        quiet = all(not item['remaining_group_members'] for item in result['teardown'])
        if short and quiet:
            shutil.rmtree(short)
            result['socket_scratch_retained'] = None
        else:
            result['socket_scratch_retained'] = str(short) if short else None
        # Preserve state on any failure/uncertainty; no recursive deletion of an install.
        (evidence / 'smoke.json').write_text(json.dumps(result, indent=2) + '\n')
    return 0 if result['status'] == 'launched' else 1


if __name__ == '__main__':
    raise SystemExit(main())
