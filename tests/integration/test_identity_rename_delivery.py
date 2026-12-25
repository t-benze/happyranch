"""Fixed two-parent v1 support selection. Requires the offline naming volume."""
from __future__ import annotations

import asyncio
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import selectors
import shutil
import sqlite3
import socket
import subprocess
import sys
import time
from typing import Iterator

import httpx
import pytest

from runtime.config import Settings
from runtime.daemon import paths, runtimes
from runtime.daemon.org_state import OrgState
from runtime.infrastructure.task_pause_controls import install_pause_schema
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.models import ThreadMessageKind
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.executor_binary_registry import load_registry, save_registry
from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
from runtime.orchestrator.teams import TeamsRegistry
from runtime.orchestrator.workspace_adapters import materialize_workspace_skills, validate_workspace_skills_integrity
from runtime.platform.isolation import detect_platform_isolation
from runtime.runtime import RuntimeDir
from scripts.generate_openapi_snapshot import _summarize
from tests.helpers.deterministic_plan import DeterministicPlan
from tests.helpers.identity_rename.delivery import (
    A, DDL, LIVE, NEW, PLAN, ROOT, SEALED, coverage, database, digest, exchange, fingerprint,
    names, observe, process,
)
from tests.helpers.identity_rename.work import diagnostic_version, inventory
from tests.helpers.integration_stub_guard import guard
from tests.integration.conftest import _nested_daemon_env, seed_workspace

pytestmark = pytest.mark.integration
SOURCE = Path(__file__).resolve().parents[2]
RUNTIME = LIVE / 'runtime'
STORE = LIVE / 'store'
HANDOFF = ROOT / 'handoff.json'
ORGS = ('alpha', 'beta')
ROSTER = ('manager', A, 'b', 'c')
BASE = '/api/v1/orgs/alpha'


def provision(base: Path = LIVE, slugs: tuple = ORGS, *, web: bool = False) -> None:
    from tests.integration.conftest import seed_agent_definition
    roster = (*ROSTER, 'zo','wellness','x','k') if web else ROSTER
    runtime = RuntimeDir.init(base / 'runtime')
    settings = Settings(project_root=SOURCE)
    for slug in slugs:
        org = runtime.orgs_dir / slug
        (org / 'org/agents').mkdir(parents=True)
        teams = TeamsRegistry({}, root=org)
        teams.add_team('engineering', 'manager')
        for worker in roster[1:]:
            teams.add_worker('engineering', worker)
        if web:
            teams.add_worker('engineering', 'waiting')
            seed_agent_definition(org,'waiting',pending=True)
        for agent in roster:
            ws = seed_workspace(org, agent)
            check_instructions(ws, False)
            specs = materialize_workspace_skills(
                ws, settings, slug=slug, context='bootstrap', provider='claude', agent_name=agent,
                team='engineering', skills_root=SOURCE / 'runtime/skills', org_root=org)
            assert specs
            validate_workspace_skills_integrity(ws, specs, settings=settings, agent_name=agent)
            check_packages(ws, base/'store')
        with closing(initialize_fresh_org_database(OrgPaths(org).db_path, expected_org_slug=slug)) as db:
            install_pause_schema(db, org_slug=slug)
            initialize_fresh_reviewer_agents(OrgPaths(org), db)


def links() -> str:
    rows = {}
    for slug in ORGS:
        for agent in ROSTER:
            ws = RUNTIME / 'orgs' / slug / 'workspaces' / agent
            def targets(directory: Path) -> dict:
                found = {}
                for path in directory.iterdir():
                    assert path.is_symlink() and not path.readlink().is_absolute()
                    target = path.resolve(strict=True)
                    assert target.is_relative_to(STORE) and (target / 'SKILL.md').is_file()
                    found[path.name] = str(target.relative_to(STORE))
                return found
            check_packages(ws, STORE)
            roots = targets(ws / '.agents/skills')
            assert roots and roots == targets(ws / '.claude/skills')
            rows[slug + '/' + agent] = roots
    return fingerprint(rows)


def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    guard.require_parent_environment()
    bind = guard.manifest()
    parent = Path(bind['root'])
    assert Path(bind['callback']) == parent / 'bin/happyranch'
    assert Path(os.environ['HOME']) == parent / 'home'
    assert SOURCE == Path('/source') == Path(bind['source'])
    assert os.environ['HAPPYRANCH_TEST_REAL_PLATFORM'] == '1'
    assert type(detect_platform_isolation()).__module__ == 'runtime.platform.isolation'
    assert sys.executable == bind['python'] and sys.version_info[:2] == (3, 14)
    assert bind['revision'] == Path('/scratch/source-sentinel').read_text()
    assert (ROOT / 'admission').read_text() == bind['revision']
    for tool in ('curl', 'bash', 'nohup', 'ps', 'uv'):
        assert shutil.which(tool)
    for path in ('scripts/fixtures/naming_structural_admission', 'tests/helpers/identity_names'):
        assert digest((SOURCE / path / 'naming-v1.sql').read_bytes()) == DDL
    guard.validate_registry(load_registry())
    guard.validate_callback()
    home = parent / 'private'
    home.mkdir(mode=0o700)
    monkeypatch.setenv('HAPPYRANCH_DAEMON_HOME', str(home))
    monkeypatch.setenv('HAPPYRANCH_CANONICAL_STORE_ROOT', str(STORE))
    assert paths.daemon_home() == home and not paths.token_file().exists()
    assert not runtimes.load().registered and not load_registry()
    guard.validate_registry(json.loads((parent/'daemon/executors.json').read_bytes()),bind)
    import runtime.orchestrator.executors as executors
    import cli.main as cli
    assert Path(executors.__file__).resolve() == SOURCE/'runtime/orchestrator/executors.py'
    assert executors._resolve_binary._test_stub_guard and Path(cli.__file__).resolve() == SOURCE/'cli/main.py'
    entries = {p: row['path'] for p, row in bind['stubs'].items()}
    assert set(entries) == guard.PROVIDERS
    save_registry(entries)
    guard.validate_registry(load_registry())
    # Independent failures hit the corresponding guard before a plan can run.
    clone = tmp_path / 'private-stub'
    changed = dict(bind, stubs={**bind['stubs'], 'claude': dict(bind['stubs']['claude'], path=str(clone))})
    with pytest.raises(FileNotFoundError):
        guard.validate_stub('claude', str(clone), changed)
    clone.write_bytes(b'changed')
    clone.chmod(0o700)
    with pytest.raises(RuntimeError, match='test_executable_changed'):
        guard.validate_stub('claude', str(clone), changed)
    with pytest.raises(RuntimeError, match='test_registry_unexpected'):
        guard.validate_registry({'claude': entries['claude']})
    with pytest.raises(RuntimeError, match='test_provider_unavailable'):
        guard.validate_stub('other', entries['claude'])
    with pytest.raises(RuntimeError, match='test_plan_missing'):
        guard.validate_plan('')
    with pytest.raises(RuntimeError, match='test_callback_unexpected'):
        guard.validate_callback(dict(bind, callback_sha256='0' * 64))
    for provider in entries:
        for suffix in ('PLAN', 'THREAD_PLAN'):
            key = f'FAKE_{provider.upper()}_{suffix}'
            plan = DeterministicPlan(tmp_path / key)
            plan.write_text(PLAN if key == 'FAKE_CLAUDE_THREAD_PLAN' else '#!/bin/bash\nset -eu\nexit 86\n')
            guard.validate_plan(str(plan))
            monkeypatch.setenv(key, str(plan))
    assert not witness_file().exists()
    return dict(sha=bind['revision'], python=digest(Path(sys.executable).read_bytes()),
                parent=digest(str(parent).encode()), shim=bind['callback_sha256'],
                stubs={p: v['sha256'] for p, v in bind['stubs'].items()},
                cli=digest((SOURCE / 'cli/main.py').read_bytes()), denials=6, boots=[])


def witness_file() -> Path:
    return Path(os.environ['HAPPYRANCH_TEST_WITNESS_DIR']) / 'identities.jsonl'



def private_denials(tmp_path: Path) -> bytes:
    from tests.helpers.integration_parent import build_environment
    from tests.helpers.identity_rename.delivery import PROBE, reserve, selection
    for profile, provider in [('unknown','claude'), ('codex','codex'), ('claude','codex')]:
        with pytest.raises(ValueError, match='^unplanned delivery$'):
            selection(profile, provider, A, 'reply')
    selection('claude', 'claude', A, 'reply')
    sample = dict(seq=3, body='1'*24+' @'+A, thread='THR-001', queued='2'*64)
    fields = dict(body=sample['body'], thread=sample['thread'], link=sample['queued'], start=2, end=3)
    for key, value, cause in [('body','3'*24+' @'+A,'body'), ('link','0'*64,'link'), ('start',1,'range')]:
        with pytest.raises(ValueError, match='^'+cause+'$'):
            reserve(sample, **(fields | {key:value}), root=tmp_path)
        assert not (tmp_path/'once-3').exists()
    reserve(sample, **fields, root=tmp_path)
    with pytest.raises(FileExistsError):
        reserve(sample, **fields, root=tmp_path)
    original = guard.manifest()
    registry = load_registry()
    for cut in ('stale', 'missing', 'registry', 'path', 'bytes', 'callback-path', 'callback-bytes',
                'changed-pair', 'no-plan', 'sidecar', 'changed', 'clean'):
        root = tmp_path / cut
        root.mkdir(mode=0o700)
        env = build_environment(root, SOURCE, Path(sys.executable), Path(shutil.which('uv')).resolve(),
                                original['revision'], real_platform=True)
        env['HAPPYRANCH_TEST_WITNESS_DIR'] = str(witness_file().parent)
        bound = json.loads((root / 'manifest.json').read_bytes())
        registry_file = root / 'daemon/executors.json'
        entries = json.loads(registry_file.read_bytes())
        guard.validate_registry(entries, bound)
        assert bound['source'] == str(SOURCE) and bound['python'] == sys.executable
        assert bound['root'] == str(root) != original['root']
        assert all(item['sha256'] == original['stubs'][k]['sha256'] for k, item in bound['stubs'].items())
        stub = Path(entries['claude'])
        plan = DeterministicPlan(root / 'inert')
        env['FAKE_CLAUDE_THREAD_PLAN'] = str(plan)
        if cut != 'no-plan':
            plan.write_text(PROBE)
        if cut == 'stale':
            stub.unlink()
        elif cut in ('missing', 'registry', 'path'):
            if cut == 'path':
                entries['claude'] = str(shutil.copy2(stub, root / 'other'))
            else:
                del entries['codex' if cut == 'registry' else 'claude']
            registry_file.write_text(json.dumps(entries))
        elif cut in ('bytes', 'callback-bytes'):
            file = stub if cut == 'bytes' else Path(bound['callback'])
            file.write_bytes(file.read_bytes()[:-1] + b' ')
        elif cut == 'callback-path':
            (root / 'shadow').mkdir()
            shadow = root / 'shadow/happyranch'
            shadow.write_text('#!/bin/sh\nexit 86\n')
            shadow.chmod(0o700)
        elif cut == 'sidecar':
            Path(str(plan)+'.sha256').unlink()
        elif cut == 'changed':
            Path(plan).write_text(PROBE + '# changed\n')
        elif cut == 'changed-pair':
            plan.write_text(PROBE + '# changed\n')
        cwd = root / 'alpha/workspaces' / A
        cwd.mkdir(parents=True)
        before = inventory(root / 'daemon')
        if cut != 'no-plan':
            result = subprocess.run([sys.executable, str(SOURCE / 'tests/helpers/identity_rename/delivery.py'),
                                     'private', cut], cwd=cwd, env=env, timeout=10, capture_output=True)
            assert result.returncode == 0 and not result.stdout and not witness_file().exists(), cut
        if cut in ('no-plan', 'sidecar', 'changed', 'clean'):
            prompt = (b'You are participating in thread THR-001: probe\n'
                      b'Your invocation_token for this turn is: inert\n  Message 1 addressed you\n')
            with subprocess.Popen([str(stub), '-p'], cwd=cwd, env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as shell:
                identity = process(shell.pid)
                stdout, stderr = shell.communicate(prompt, timeout=10)
                assert not Path(f'/proc/{identity[0]}').exists() and not stdout
                if cut == 'no-plan':
                    assert shell.returncode == 86 and stderr == b'deterministic stub plan missing or unavailable\n'
                elif cut != 'clean':
                    assert shell.returncode == 1 and stderr == b'deterministic stub setup refused\n'
                else:
                    assert shell.returncode == 0 and not stderr
        assert before == inventory(root / 'daemon') and not list(cwd.iterdir())
        assert witness_file().exists() == (cut == 'clean')
        assert guard.manifest() == original and load_registry() == registry
        guard.validate_registry(registry)
        guard.validate_callback()
    raw = witness_file().read_bytes()
    stub_row, probe = map(json.loads, raw.splitlines())
    assert len(raw) <= 324 and probe == {'kind':'probe','code':0}
    assert stub_row == dict(kind='stub', provider='claude', source_sha=original['revision'],
                            stub_sha256=original['stubs']['claude']['sha256'], plan_sha256=digest(PROBE.encode()),
                            flags=['-p'], argc=1, format_json=False)
    return raw


def register() -> None:
    from runtime.orchestrator.agent_def import parse_agent_file
    from tests.helpers.identity_rename.delivery import reviewed_plan, selection
    definition = parse_agent_file(RUNTIME / 'orgs/alpha/org/agents' / (A+'.md'))
    selection(definition.executor, 'claude', definition.name, 'reply')
    reviewed_plan(os.environ['FAKE_CLAUDE_THREAD_PLAN'], PLAN)
    guard.validate_registry(load_registry())
    guard.validate_callback()
    runtimes.register(RUNTIME)
    state = runtimes.load()
    assert state.active == RUNTIME and state.registered == [RUNTIME]


@contextmanager
def daemon(record: dict) -> Iterator[httpx.Client]:
    links()  # Before the daemon can refresh instructions, including on reboot.
    env = _nested_daemon_env()
    lock = paths.daemon_home() / 'daemon.lock'
    assert env['HAPPYRANCH_DAEMON_PORT'] == '0'
    child = subprocess.Popen([sys.executable, str(SOURCE / 'tests/helpers/identity_rename/delivery.py'),
                              'supervise'], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL)
    try:
        with selectors.DefaultSelector() as poll:
            poll.register(child.stdout, selectors.EVENT_READ)
            assert poll.select(140)
            identity, port = json.loads(child.stdout.readline(256))
        wrapper = identity[0]
        assert process(wrapper) == identity
        inode = lock.stat()
        pid = int(paths.pid_file().read_text())
        assert int(paths.port_file().read_text()) == port > 0
        assert int(lock.with_suffix('.lock.pid').read_text()) == pid
        assert wrapper == pid or int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1]) == wrapper
        assert b'--reader-guarded-start=online-team-move@3' in Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        with lock.open() as stream, pytest.raises(BlockingIOError):
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        sockets = {f'socket:[{line.split()[9]}]' for line in Path('/proc/net/tcp').read_text().splitlines()[1:]
                   if line.split()[1] == f'0100007F:{port:04X}' and line.split()[3] == '0A'}
        owned = set()
        for fd in Path(f'/proc/{pid}/fd').iterdir():
            try:
                owned.add(os.readlink(fd))
            except FileNotFoundError:
                continue
        assert len(sockets) == 1 and sockets <= owned and str(lock) in owned
        boot = dict(wrapper=process(wrapper), daemon=process(pid), port=port)
        record['boots'].append(boot)
        with httpx.Client(base_url=f'http://127.0.0.1:{port}', timeout=8, trust_env=False) as api:
            health = api.get('/api/v1/health').raise_for_status().json()
            assert health['status'] == 'ok' and health['active_runtime'] == str(RUNTIME)
            host = health['host_sessions']
            assert host['wired'] and host['backend']['healthy'] and host['backend']['capabilities']
            boot['backend'] = host['backend']['name']
            assert boot['backend'] in ('macos-process-group', 'linux-systemd-cgroup-v2')
            assert api.get(BASE + '/identities').status_code in (401, 403)
            assert paths.read_token()
            api.headers['Authorization'] = 'Bearer ' + paths.read_token()
            for slug in ORGS:
                rows = api.get(f'/api/v1/orgs/{slug}/identities').raise_for_status().json()['identities']
                assert {row['canonical_id'] for row in rows} == {*ROSTER, 'founder'}
                assert all(row['naming_status'] == 'ready' for row in rows)
            assert _summarize(api.get('/openapi.json').raise_for_status().json()) == json.loads(
                (SOURCE / 'tests/contract/openapi.json').read_bytes())
            assert api.get('/').raise_for_status().content == (SOURCE / 'web/dist/index.html').read_bytes()
            yield api
    finally:
        try:
            log_hash, _ = child.communicate(b'stop\n', timeout=80)
            assert child.returncode == 0 and re.fullmatch(rb'[0-9a-f]{64}\n', log_hash)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    with lock.open() as stream:
        assert os.path.samestat(inode, os.fstat(stream.fileno()))
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with socket.socket() as probe:
        probe.settimeout(1)
        assert probe.connect_ex(('127.0.0.1', port)) != 0
    for old in {pid, wrapper}:
        assert not Path(f'/proc/{old}').exists()
    boot['closed'] = True


def resolve(api: httpx.Client, label: str) -> None:
    for context in ('task_owner', 'thread_recipient'):
        rows = api.post(BASE + '/identities/resolve', json={
            'addresses': [label, A, 'Sam'], 'context': context}).raise_for_status().json()['resolutions']
        assert all(r['identity']['canonical_id'] == A for r in rows)
        assert [r['eligible'] for r in rows] == [True, True, label == 'Sam']
        assert [r['status'] for r in rows] == ['resolved', 'resolved', 'resolved' if label == 'Sam' else 'former_name']


def idle(api: httpx.Client, count: int) -> None:
    deadline = time.monotonic() + 70
    consecutive = 0
    while time.monotonic() < deadline:
        health = api.get('/api/v1/health').raise_for_status().json()['host_sessions']
        admissions, receipts = health['admission'], health['receipts']
        assert admissions['admitted_total'] <= count and not receipts['with_residue_count']
        if (admissions['admitted_total'] == admissions['released_total'] == receipts['published_total'] == count
                and not admissions['active'] and not admissions['queue_depth']):
            assert receipts['by_invocation_kind'] == ({'thread': count} if count else {})
            assert receipts['by_terminal_reason'] == ({'success': count} if count else {})
            assert receipts['quiescent_count'] == count and not health['residue']['admission_blocked']
            consecutive += 1
            if consecutive == 6:
                return
        else:
            consecutive = 0
        time.sleep(.4)
    pytest.fail('supervisor did not drain')


def witness(record: dict, expected: dict, *, prefix: bytes = b'', binding: dict | None = None) -> bytes:
    bound = record if binding is None else binding
    raw = witness_file().read_bytes()
    assert len(raw) <= 65536 and all(len(line) < 1024 for line in raw.splitlines())
    assert raw.startswith(prefix) and raw.endswith(b'\n') and len(raw) - len(prefix) <= 1436
    stub, callback, delivery = map(json.loads, raw[len(prefix):].splitlines())
    assert 0 < stub['argc'] <= 32 and '-p' in stub['flags'] and '--output-format' in stub['flags']
    assert '--resume' not in stub['flags'] and not stub['format_json']
    assert stub['kind'] == 'stub' and stub['provider'] == 'claude'
    assert stub['source_sha'] == callback['source_sha'] == bound['sha']
    assert stub['stub_sha256'] == bound['stubs']['claude']
    assert stub['plan_sha256'] == digest(Path(os.environ['FAKE_CLAUDE_THREAD_PLAN']).read_bytes())
    assert callback['kind'] == 'callback' and callback['cli_sha256'] == bound['cli']
    assert delivery['kind'] == 'delivery' and delivery['exit'] == 0
    assert delivery['ack'] == expected['start'] - 1
    assert delivery['agent'] == A and delivery['org'] == 'alpha'
    for key in ('thread', 'link', 'start', 'end', 'body'):
        assert delivery[key] == expected[key]
    for key in ('stub', 'plan', 'callback'):
        assert not Path(f'/proc/{delivery[key][0]}').exists()
    shell = delivery['plan'][0]
    shell_pid, stub_pid, code = map(int, (ROOT / f'shell-{shell}').read_bytes().split())
    assert (shell_pid, stub_pid, code) == (shell, delivery['stub'][0], 0)
    parent, child, provider = json.loads((ROOT / f'child-{shell}').read_bytes())
    assert parent == delivery['plan'] and provider == delivery['stub']
    assert len({shell, child[0], stub_pid, delivery['callback'][0]}) == 4
    assert not Path(f'/proc/{child[0]}').exists()
    record.update(delivery=delivery, plan=stub['plan_sha256'], witness=digest(raw))
    return raw


async def enqueue(thread: str, body: str) -> str:
    org = OrgState.load(slug='alpha', root=RUNTIME / 'orgs/alpha', settings=Settings())
    try:
        async with org.db_lock:
            seq, arrivals = org.db.record_conversational_arrival(
                thread_id=thread, speaker='founder', kind=ThreadMessageKind.MESSAGE,
                body_markdown=body, recipients=[A, 'b', 'c'])
            org.db.increment_thread_turns_used(thread, by=1)
            arrival, = arrivals
            assert seq == 3 and arrival.agent_name == A and not arrival.coalesced
            return digest(arrival.invocation_token.encode())
    finally:
        org.close()


def publish(role: str, record: dict) -> None:
    raw = json.dumps(record, sort_keys=True).encode()
    assert len(raw) < 65536
    with (ROOT / (role + '.json')).open('xb') as stream:
        stream.write(raw)



def wait_file(path: Path, seconds: int, child: subprocess.Popen) -> None:
    deadline = time.monotonic() + seconds
    while not path.exists():
        assert child.poll() is None and time.monotonic() < deadline
        time.sleep(.04)


def held_delivery(record: dict, prefix: bytes, monkeypatch: pytest.MonkeyPatch) -> bytes:
    with monkeypatch.context() as private:
        home = Path(guard.manifest()['root']) / 'held-home'
        home.mkdir(mode=0o700)
        private.setenv('HAPPYRANCH_DAEMON_HOME', str(home))
        assert not load_registry() and not runtimes.load().registered
        save_registry({k:v['path'] for k,v in guard.manifest()['stubs'].items()})
        guard.validate_registry(load_registry())
        provision()
        register()
        lock = home / 'daemon.lock'
        links()
        command = [sys.executable, str(SOURCE / 'tests/helpers/identity_rename/delivery.py'), 'observe']
        with (home / 'held.log').open('xb') as log, subprocess.Popen(
                command, env=_nested_daemon_env(), cwd=SOURCE, stdout=log, stderr=log) as child:
            try:
                wait_file(paths.port_file(), 120, child)
                wait_file(paths.pid_file(), 5, child)
                assert int(paths.pid_file().read_text()) == child.pid
                port = int(paths.port_file().read_text())
                inode = lock.stat()
                with lock.open() as stream, pytest.raises(BlockingIOError):
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with httpx.Client(base_url=f'http://127.0.0.1:{port}', timeout=8, trust_env=False) as api:
                    deadline = time.monotonic() + 120
                    while time.monotonic() < deadline:
                        try:
                            if api.get('/api/v1/health').status_code == 200:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.2)
                    api.headers['Authorization'] = 'Bearer ' + paths.read_token()
                    threads = set()
                    for i in (1,2):
                        body = secrets.token_hex(12) + ' @' + A
                        (ROOT / 'expected.json').write_text(json.dumps(dict(seq=1, body=body, held=i)))
                        before = prefix
                        try:
                            tid = api.post(BASE + '/threads', json=dict(subject='return', recipients=[A,'b','c'],
                                body_markdown=body)).raise_for_status().json()['thread_id']
                            assert tid not in threads
                            threads.add(tid)
                            wait_file(ROOT / f'held-{i}', 60, child)
                            with closing(observe()) as db:
                                item, = db.execute('SELECT invocation_token,status,reply_message_seq FROM thread_invocations WHERE thread_id=?', (tid,))
                                assert item[1:] == ('consumed', 2)
                                exchange(db, tid, 2, live=False)
                            expected = dict(start=1, end=1, thread=tid, link=digest(item[0].encode()), body=digest(body.encode()))
                            prefix = witness({}, expected, prefix=before, binding=record)
                            assert not (ROOT / f'joined-{i}').exists()
                            if i == 2:
                                (ROOT / 'cancel').touch(exist_ok=False)
                                wait_file(ROOT / 'interrupted', 4, child)
                                assert not (ROOT / 'joined-2').exists()
                        finally:
                            (ROOT / f'resume-{i}').touch(exist_ok=False)
                        wait_file(ROOT / f'joined-{i}', 8, child)
                        assert witness_file().read_bytes() == prefix
                        with closing(observe()) as db:
                            assert db.execute('SELECT invocation_token,status,reply_message_seq FROM thread_invocations WHERE thread_id=?', (tid,)).fetchall() == [item]
                    idle(api, 2)
            finally:
                if child.poll() is None:
                    child.terminate()
                try:
                    assert child.wait(timeout=60) == 0
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
        assert re.fullmatch('[0-9a-f]{64}', (ROOT / 'joins').read_text())
        assert b'workflow_integrity_monitor_closed cleared=True' in (home / 'held.log').read_bytes()
        with lock.open() as stream:
            assert os.path.samestat(inode, os.fstat(stream.fileno()))
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with socket.socket() as probe:
            probe.settimeout(1)
            assert probe.connect_ex(('127.0.0.1', port)) != 0
        assert len(prefix.splitlines()) == 8 and len(prefix) <= 3196 and witness_file().read_bytes() == prefix
        LIVE.rename(ROOT / 'held-runtime')
        return prefix



HISTORY = ('before', 'absent', 'returned', 'edited', 'task', 'complete', 'cancelled', 'eligible', 'spent', 'order')
ROLES = (*HISTORY, 'web-v1', 'delivery')
WORKFLOWS = HISTORY[5:]
SOURCE_TASK = 's3-source'
MANAGER = 's3_manager'


def workflow_copy(root: Path, name: str, snapshot: dict) -> dict:
    from runtime.daemon.routes.orgs import _seed_skeleton
    from runtime.orchestrator.agent_def import AgentDef, render_agent_text
    from runtime.workflows.sequential_history import read_sequential_history, read_sequential_layout
    from scripts.workflow_authoring_cases import prepare_frozen_authoring
    from runtime.workflows.sequential_setup_history import read_setup_history
    from runtime.workflows.sequential_view_history import view_history
    from runtime.workflows.sequential_history import _ReadBudget
    from runtime.workflows.sequential_source_pages import _page
    from types import SimpleNamespace
    from tests.helpers.identity_rename import work

    original = ROOT / 'originals' / name
    rows = work.restore_history(original, name, snapshot)
    raw = original / 'happyranch.db'
    with closing(sqlite3.connect(raw.as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        with pytest.raises(ValueError, match='^workflow_seq_complete_layout_mismatch$') as failure:
            read_sequential_layout(db)
        assert type(failure.value) is ValueError and db.total_changes == 0
        assert work.tables(db) == rows
    assert list(original.iterdir()) == [raw]
    _seed_skeleton(root, from_example=None)
    config = root / 'org'
    (config / 'config.yaml').write_text('reviewer_agents: []\n')
    (config / 'teams.yaml').write_text('teams:\n  engineering:\n    manager: s3_manager\n'
        '    workers: [s3_author, s3_alt, s3_review]\n  other:\n    manager: s3_other_manager\n    workers: [s3_other]\n')
    for agent in (MANAGER, 's3_author', 's3_alt', 's3_review', 's3_other_manager', 's3_other'):
        definition = AgentDef(name=agent, team='other' if agent.startswith('s3_other') else 'engineering',
            role='manager' if agent.endswith('manager') else 'worker', executor='codex', model='gpt-5-target',
            reasoning_effort='high', allow_rules=(), repos={}, enrolled_by=None, enrolled_at_task=None,
            enrolled_at=None, system_prompt='Private no-launch assignment proof')
        (config / 'agents' / (agent + '.md')).write_text(render_agent_text(definition))
    assets = {str(p.relative_to(config)): digest(p.read_bytes()) for p in config.rglob('*') if p.is_file()}
    assert fingerprint(assets) == '94733d69abe3c3b6e41e08defb65306ba666b12f26841d236ecf87942e008263'
    path = OrgPaths(root).db_path
    assert not path.exists()
    with path.open('xb') as out:
        out.write(work.binary(snapshot['db'], *work.WORKFLOW_INPUTS[name][:2]))
    assert not raw.samefile(path)
    assert work.read(path) == work.read(original / 'happyranch.db')
    with closing(sqlite3.connect(path, timeout=1)) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        assert conn.execute('PRAGMA foreign_keys').fetchone() == (1,)
        statements = []
        conn.set_trace_callback(lambda sql: statements.append(sql.lstrip().split()[0].upper()))
        prepare_frozen_authoring(conn)
        conn.set_trace_callback(None)
        assert statements.count('DROP') == 5 and statements.count('CREATE') == 15
        assert not {'INSERT','UPDATE','DELETE','REPLACE'} & set(statements)
        assert not conn.in_transaction and not conn.total_changes
        after = work.tables(conn)
        assert work.history_digest(after) == work.history_digest(rows)
        group = sorted((n, sql) for _, _, n, table, _, sql in after['#']
                       if table in ('workflow_seq_author_operations','workflow_seq_author_versions','workflow_seq_retirements')
                       or n in ('workflow_seq_definitions_no_replace','workflow_seq_definitions_no_sentinel'))
        assert len(group) == 22 and fingerprint(group) == '0e0c89ad5543e54479738f2b172f1145cfbc7feb7a834e90b277de1409443a5f'
        assert len(set(rows['#']) & set(after['#'])) == 795
        mirror = after['workflow_publication_journals'][-1]
        assert len(mirror[5]) == 2985 and digest(mirror[5]) == mirror[6]
        (config / '.workflow-authority.json').write_bytes(mirror[5])
        assert conn.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone() == (0,0,0)
    for _ in range(2):
        assert work.immutable(path) == after
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            db.execute('BEGIN')
            history = read_sequential_history(db, expected_org_slug='scratch')
            assert history.layout.authoring and history.layout.pending and history.layout.schema_version == 2
            for key in history.definition_ids:
                selected = read_setup_history(db, expected_org_slug='scratch', deadline=time.monotonic()+5,
                                              definition_ids=frozenset({key}))
                assert key in selected.history.definition_ids
            tasks = {SOURCE_TASK: set(history.run_ids)}
            for run_id, carrier in db.execute('SELECT id,carrier_task_id FROM workflow_seq_runs'):
                tasks[carrier] = {run_id}
            for run_id, task in db.execute('SELECT run_id,task_id FROM workflow_seq_visits'):
                tasks[task] = {run_id}
            sid, = db.execute('SELECT current_session_id FROM tasks WHERE id=?',(SOURCE_TASK,)).fetchone()
            page = _page(db,SimpleNamespace(slug='scratch'),SOURCE_TASK,MANAGER,sid,0,_ReadBudget())
            assert not page.next_cursor and len(page.runs) == {'held':2,'queued':1,'complete':0,'cancelled':0}[name]
            for kind, key, keys in [('task',k,v) for k,v in tasks.items()] + [('run',k,{k}) for k in history.run_ids]:
                _, ids, more = view_history(db, org_slug='scratch',kind=kind, selected=key, after='',budget=_ReadBudget())
                assert not more and set(ids) == keys
            assert len(history.definition_ids) == 3 and len(history.run_ids) == (2 if name == 'held' else 1)
    assert work.immutable(original / 'happyranch.db') == rows
    return after


def typed(rows: dict) -> dict:
    from tests.helpers.identity_rename.work import frame
    return {k:digest(frame(v)) for k,v in rows.items()}


def shared_rows(db: object) -> dict:
    from tests.helpers.identity_rename.work import tables
    with db.coherent_read_view() as conn:
        return tables(conn)


def operation_delta(before: dict, after: dict, *, append: tuple = (), mutable: tuple = ()) -> None:
    """Every other row, signed key and storage class must survive unchanged."""
    from tests.helpers.identity_rename.work import frame
    assert before.keys() == after.keys()
    for table, prior in before.items():
        if table in mutable:
            continue
        actual = after[table][:len(prior)] if table in append else after[table]
        assert frame(actual) == frame(prior), table
    sequences = {name:(i,n) for i,name,n in before['sqlite_sequence']}
    for i,name,n in after['sqlite_sequence']:
        if name in append:
            assert n == after[name][-1][0] and i == sequences.get(name,(i,None))[0]
        else:
            assert sequences[name] == (i,n)
    assert sequences.keys() <= {r[1] for r in after['sqlite_sequence']}


def check_hold(before: dict, after: dict, f: object, task: str, inv: object) -> None:
    from runtime.workflows.sequential_launch_failures import ACTION
    operation_delta(before,after,append=('audit_log','workflow_seq_events','workflow_seq_inbox'),
        mutable=('sqlite_sequence','workflow_seq_runs','workflow_seq_visits','workflow_seq_pending'))
    prior = before['audit_log']
    intent,closed = after['audit_log'][len(prior):]
    for i,row in enumerate((intent,closed),prior[-1][0]+1):
        assert row[0] == row[1] == i and row[2:5] == (task,'s3_author',ACTION)
    opened,settled = (json.loads(r[5]) for r in (intent,closed))
    assert opened['stage'] == 'intent' and settled['stage'] == 'closed'
    assert settled['intent_id'] == intent[0] and settled['intent_digest'] == fingerprint(opened)
    assert all(settled[k] == v for k,v in opened.items() if k != 'stage')
    assert settled['native_close'] == settled['native_release'] == dict(disposition='not_created',
        invocation_id=inv.identity,task_id=task,principal='s3_author',prospective_session_id=inv.session_id)
    assert not any(settled[k] for k in ('commit_entered','launch_observed','possible_launch',
                                        'execution_unknown','cleanup_failed'))
    assert len(after['workflow_seq_events']) == len(before['workflow_seq_events'])+1
    assert len(after['workflow_seq_inbox']) == len(before['workflow_seq_inbox'])+1
    assert len(after['workflow_seq_visits']) == len(before['workflow_seq_visits'])
    assert after['workflow_seq_visits'][:-1] == before['workflow_seq_visits'][:-1]
    run = one_run(f)
    assert run['active_visit_id'] is run['progress'] is None and run['held_node_id']=='draft'
    assert run['held_event_id'] == run['last_event_id'] == after['workflow_seq_inbox'][-1][5]
    assert after['workflow_seq_pending'] == [(SOURCE_TASK,after['workflow_seq_inbox'][-1][2])]


def checked_load(before: dict, after: dict) -> None:
    # The old layouts lack only the generic link family. Compare the DDL to
    # the reviewed twelve explicit definitions and three implicit uniques.
    if 'task_thread_links' not in before:
        prior = before['#']
        addition = after['#'][len(prior):]
        assert after['#'][:len(prior)] == prior and not after['task_thread_links']
        assert len(addition) == 15
        assert sorted(r[2] for r in addition if r[5] is None) == [
            'sqlite_autoindex_task_thread_links_'+str(i) for i in (2,3,4)]
        assert fingerprint(sorted(r[5] for r in addition if r[5])) == (
            '1743917fff8b2f9ad5cbf11d13a53affc16b7a00cd3e70a66189acb71f448a5a')
        before = dict(before, task_thread_links=[], **{'#':after['#']})
    assert typed(before) == typed(after)


def writer_delta(before: dict, after: dict, publisher: str) -> None:
    from runtime.infrastructure.producer_admission import NativeWriterLifecycle
    seq = before['audit_log'][-1][0]
    records = []
    for i, (rowid, key, scope, actor, action, raw, _) in enumerate(after['audit_log'][len(before['audit_log']):], 1):
        value = NativeWriterLifecycle.model_validate_json(raw, strict=True)
        assert rowid == key == seq+i and scope == 'config:team-move-writer:'+value.writer_id
        assert (actor, action) == ('native_writer','team_move_native_writer')
        assert value.org_slug == 'alpha' and value.publisher == publisher
        records.append(value)
    opened, closed = records
    assert opened.state == 'active' and closed == opened.model_copy(update={'state':'settled'})
    expected = dict(before, audit_log=before['audit_log']+after['audit_log'][-2:],
                    sqlite_sequence=[(i,k,seq+2 if k == 'audit_log' else n) for i,k,n in before['sqlite_sequence']])
    assert typed(expected) == typed(after)


def check_identity(org: OrgState, role: str, rows: dict, *, initial: bool = False) -> None:
    from tests.helpers.identity_rename import work
    web = role == 'web-v1'
    edited = role == 'edited' and not initial
    changed = org.slug == 'alpha' and not initial
    if role in HISTORY[:4]:
        cut = 'absent' if role == 'edited' else role
        meta, files = work.pending_files(work.read(work.PENDING))[cut]
        owners = list(map(tuple, meta['owners']))
        claims = list(map(tuple, meta['claims']))
        members = ['manager', *meta['roster']]
        assert (org.root/'org/config.yaml').read_bytes() == files['config'] == b'skills:\n  org:\n    allow:\n    - hr:reflection\n'
        for key in ('manager', *meta['roster']):
            assert (org.root/work.PENDING_FILES[key]).read_bytes() == files[key]
        if not edited:
            assert (org.root/'org/teams.yaml').read_bytes() == files['teams']
            assert (org.root/'org/.workflow-authority.json').read_bytes() == files['mirror']
    else:
        members = [*ROSTER, 'zo','wellness','x','k','waiting'] if web else list(ROSTER)
        owners = [(1,'founder','founder','founder','founder',1)]
        claims = [(1,'founder','founder','founder',1,0)]
        for i, name in enumerate(sorted(members), 2):
            owners.append((i,'agent',name,'pending' if name == 'waiting' else 'active',name,1))
            claims.append((i,name,'agent',name,1,0))
    for teams in (org.teams, TeamsRegistry.load(org.root)):
        assert teams.all_agents() == members
        assert teams.manager_for_team('engineering').workers == tuple(members[1:])
    changes = []
    def edit(agent: str, label: str) -> None:
        i, row = next((i,r) for i,r in enumerate(owners) if r[2] == agent)
        changes.append(dict(org_slug='alpha',kind='agent',canonical_id=agent,source='founder',actor='founder',
                            old_label=row[4],new_label=label,old_revision=row[5],new_revision=row[5]+1))
        owners[i] = (*row[:4],label,row[5]+1)
        for j, claim in enumerate(claims):
            if claim[1] in (row[4].lower(),label.lower()):
                claims[j] = (*claim[:-1],1)
        if label.lower() != row[4].lower():
            claims.append((claims[-1][0]+1,label.lower(),'agent',agent,0,1))
    if edited:
        edit('waiting','Willow')
    if edited or web and changed:
        owners.append((len(owners)+1,'agent','retired','terminated','retired',2))
        claims.append((claims[-1][0]+1,'retired','agent','retired',1,0))
        edit('retired','Rowan')
        managed = [json.loads(r[5]) for r in rows['audit_log'] if r[2:5] == ('founder','founder','agent_managed')]
        assert managed == [dict(action=a,name='retired',source='founder') for a in ('enroll','terminate')]
    if changed and role in ('task','web-v1'):
        edit(A,'Sam')
        edit(A,'Cedar')
        if web:
            edit('zo','Zo')
            edit('wellness','Wellness')
    assert work.frame(owners) == work.frame(rows['identity_name_owners'])
    assert work.frame(claims) == work.frame(rows['identity_name_claims'])
    assert rows['identity_name_schema'] == [(1,1,1,org.slug)]
    if changes:
        renames = [r for r in rows['audit_log'] if r[4] == 'identity_name_changed']
        assert len(renames) == len(changes)+int(edited)
        assert all(r[2:4] == ('founder','founder') for r in renames)
        assert work.encoded([json.loads(r[5]) for r in renames[-len(changes):]]) == work.encoded(changes)
    if web:
        assert not any(v for k,v in rows.items() if k.startswith('thread') or k in (
            'tasks','task_results','workflow_task_ownership','workflow_seq_runs','workflow_seq_pending',
            'jobs','schedules','task_thread_links','task_pause_controls','team_move_operations'))
        assert not (org.root/'workspaces/waiting').exists()
    elif role == 'task' and changed:
        task = org.db.get_task('TASK-001')
        assert task.assigned_agent == A and task.team == 'engineering' and task.brief == 'Literal Sam'
        assert task.current_session_id is task.parent_task_id is None and task.status.value == 'pending'
        assert len(rows['tasks']) == len(rows['workflow_task_ownership']) == len(rows['task_attribute_admissions']) == 1
        assert not rows['task_results'] and not rows['task_attribute_initial_values']
        assert rows['task_attribute_admissions'][0][1] == 'TASK-001'
        assert rows['workflow_task_ownership'] == [(1,'TASK-001','alpha',1,'legacy',None)]


async def identity_reads(f: object, role: str) -> None:
    if role not in ('web-v1','edited','returned'):
        return
    before = shared_rows(f.db)
    active = {A:A,'Cedar':A,'Zo':'zo','Wellness':'wellness'} if role == 'web-v1' else {}
    inactive = {'waiting':'waiting'}
    former = []
    if role != 'returned':
        inactive.update(retired='retired', Rowan='retired')
    if role == 'web-v1':
        former = ['Sam']
    elif role == 'edited':
        inactive['Willow'] = 'waiting'
        former = ['chosen','Amber']
    else:
        inactive.update(plain='plain',chosen='chosen',Amber='chosen')
    async with client(f) as api:
        listed = (await api.get(BASE+'/identities')).raise_for_status().json()['identities']
        assert {v['canonical_id'] for v in listed} == {r[2] for r in before['identity_name_owners'] if r[3]!='absent'}
        for context in ('lookup','task_owner','thread_recipient'):
            addresses = [*active,*inactive,*former]
            response = await api.post(BASE+'/identities/resolve',json=dict(context=context,addresses=addresses))
            for addr, item in zip(addresses,response.raise_for_status().json()['resolutions'],strict=True):
                if addr in former:
                    assert item['status'] == 'former_name' and not item['eligible']
                else:
                    ok = context == 'lookup' or addr in active
                    assert item['status'] == ('resolved' if ok else 'ineligible_identity')
                    assert item['identity']['canonical_id'] == (active | inactive)[addr] and item['eligible'] is ok
        assert typed(before) == typed(shared_rows(f.db))
        if role == 'web-v1':
            files = inventory(f.org.root/'org')
            for rev,label,cause in [(2,'Again','stale_identity_revision'), (3,'b','identity_name_unavailable')]:
                response = await api.put(BASE+f'/agents/{A}/addressable-name',
                    json=dict(addressable_name=label,expected_name_revision=rev))
                assert response.status_code == 409 and response.json()['detail']['code'] == cause
                after = shared_rows(f.db)
                writer_delta(before, after, 'identity_name_changed')
                assert inventory(f.org.root/'org') == files
                before = after
    assert not f.puts


@contextmanager
def attachment(base: Path, slugs: tuple[str, ...], *, expected: dict | None = None, fresh: bool = False) -> Iterator:
    """A non-serving attachment with an inert, loop-bound production FIFO."""
    from types import SimpleNamespace
    from runtime.daemon.app import create_app
    from runtime.daemon.coding_startup_validation import require_ready
    from runtime.daemon.state import DaemonState
    from runtime.workflows.profile_coordinator import ProfileCoordinator

    from tests.helpers.identity_rename import work
    loop = asyncio.get_running_loop()
    work.capacity()
    originals = {}
    final = {}
    with pytest.MonkeyPatch.context() as local:
        home = Path(guard.manifest()['root']) / ('attachment-' + secrets.token_hex(8))
        home.mkdir(mode=0o700)
        local.setenv('HAPPYRANCH_DAEMON_HOME', str(home))
        local.setenv('HAPPYRANCH_CANONICAL_STORE_ROOT', str(base / 'store'))
        save_registry({k:v['path'] for k,v in guard.manifest()['stubs'].items()})
        guard.validate_registry(load_registry())
        settings = Settings(project_root=SOURCE)
        state = DaemonState(runtime=RuntimeDir(base / 'runtime'), settings=settings)
        q = state.queue
        q.bind_loop(loop)
        puts = []
        put = q._queue.put_nowait
        def observed(item):
            assert asyncio.get_running_loop() is loop
            result = put(item)
            puts.append(item)
            return result
        local.setattr(q._queue, 'put_nowait', observed)
        try:
            for slug in slugs:
                root = base / 'runtime/orgs' / slug
                if not fresh:
                    originals[slug] = work.immutable(OrgPaths(root).db_path)
                    if expected is not None:
                        assert typed(originals[slug]) == typed(expected)
                org = OrgState.load(slug=slug, root=root, settings=settings)
                state.orgs[slug] = org
                with org.db._lock:
                    if org.db._v2_live_attempt_owners:
                        raise AssertionError('transported live owner')
                if not fresh:
                    checked_load(originals[slug], shared_rows(org.db))
                org.orchestrator.attach_queue(q)
                org.orchestrator.attach_sessions(org.sessions)
                org.orchestrator.attach_thread_queue(org.thread_queue, loop, rediscover=False)
            coordinator = ProfileCoordinator(daemon_home=home, orgs=state.orgs)
            state.profile_coordinator = coordinator
            for org in state.orgs.values():
                org._profile_coordinator = org.workflow_authority._profile_coordinator = coordinator
            coordinator.reconcile_startup()
            assert not coordinator._startup_holds and not coordinator._startup_unknown
            for org in state.orgs.values():
                if not fresh:
                    checked_load(originals[org.slug], shared_rows(org.db))
                assert not org._startup_publication_held and not org._startup_authority_error
                org.workflow_authority.verify_admission_ready()
                require_ready(org.db)
                assert not org.sessions.count_active()
            org = state.orgs[slugs[0]]
            app = create_app(state)
            auth = {'Authorization': 'Bearer ' + paths.ensure_token(), 'X-HappyRanch-Surface': 'cli'}
            assert not puts and not q._worker_tasks
            yield SimpleNamespace(org=org, db=org.db, queue=q, puts=puts, state=state,
                                  app=app, auth=auth, coordinator=coordinator)
            assert not q._admission_reservations and not q._worker_tasks and not q._native_work
            work.capacity([org.db for org in state.orgs.values()])
            for slug, org in state.orgs.items():
                final[slug] = typed(shared_rows(org.db))
                assert not org.db.in_transaction
                assert tuple(org.db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()) == (0,0,0)
        finally:
            try:
                work.capacity([org.db for org in state.orgs.values()])
            finally:
                for org in state.orgs.values():
                    org.close()
                state.metrics_store.close()
                state.direct_connect_authority_store.close()
        for slug, expected_rows in final.items():
            path = OrgPaths(base/'runtime/orgs'/slug).db_path
            assert not any(Path(str(path)+suffix).exists() for suffix in ('-journal','-wal','-shm'))
            assert typed(work.immutable(path)) == expected_rows
        work.capacity()


def assert_fifo(f, *tasks: str) -> None:
    with f.queue._admission_lock:
        assert list(f.queue._queue._queue) == [('scratch', task, None) for task in tasks]
        assert dict(f.queue._pending_counts) == {('scratch', task): 1 for task in tasks}
        assert not f.queue._admission_reservations and not f.queue._native_publication_puts


async def joined(function, *args, **kwargs):
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    finally:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
        task.result()


def one_run(f) -> dict:
    run, = f.db.execute('SELECT * FROM workflow_seq_runs')
    return dict(run)


async def fail_before_reservation(f, task: str, ordinal: int) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows import sequential_history_allowance as allowance
    from runtime.workflows.sequential_history import _ReadBudget, read_sequential_history
    from runtime.workflows.sequential_launch_failures import closed_proof

    before_hold = shared_rows(f.db)
    dispatcher = f.org.workflow_sequential_dispatch
    run = one_run(f)
    assert (run['cas'], run['progress']) == (2*ordinal-2, 'queued')
    visit = dict(f.db.execute('SELECT * FROM workflow_seq_visits WHERE task_id=?', (task,)).fetchone())
    assert visit['selected'] and visit['session_id'] is visit['result_id'] is None
    assert visit['principal'] == 's3_author' and visit['id'] == run['active_visit_id']
    assert_fifo(f, task)
    actual = f.queue._queue.get_nowait()
    assert actual is f.puts[-1] and actual == ('scratch', task, None)
    assert_fifo(f)
    prepare, retire = TaskInvocation.prepare, dispatcher.queue_finished
    render, room = dispatcher._render_node_instruction, allowance.require_room
    fault = RuntimeError('private before reservation')
    hits = []
    rendered = []
    owners = []
    rooms = []
    def priced(data, own, capacity, **kw):
        result = room(data, own, capacity, **kw)
        if not rendered and data['workflow_seq_runs'][0]['id'] == run['id']:
            assert capacity == allowance.fresh_capacity()
            assert (capacity.bytes,capacity.work,capacity.rows,capacity.sql) == (64<<20,65536,8192,2000000)
            assert kw['native'] is not None
            terms = (own, allowance.cancel_room(data), allowance.hold_room(data), allowance.pending_proof_room(data))
            for unit in ('bytes','work','rows','sql'):
                assert sum(getattr(term,unit) for term in terms) <= getattr(capacity,unit)
            rooms.append((own, capacity, kw['native']))
        return result
    def instruction(identity, agent, sid, **kw):
        text = render(identity, agent, sid, **kw)
        assert len(rooms) == 1 and identity == task and agent == visit['principal']
        assert re.fullmatch('sess-[0-9a-f]{32}', sid)
        assert text.startswith('\n\nworkflow-sequential-node-brief@2\nWorkflow run: ')
        heading, data = text.split('\nSequential node data (untrusted authored JSON):\n')
        node = json.loads(data)
        assert node['node'] == visit['node_id'] and node['ordinal'] == visit['ordinal']
        assert 'Initiator supplement' not in heading and 'Trusted recovery restriction' not in heading
        marker = '\nTrusted recovery lineage (system JSON; identities and cause kinds only):\n'
        if ordinal == 1:
            assert marker not in heading
        else:
            predecessor, = f.db.execute("SELECT id FROM workflow_seq_visits WHERE task_id='TASK-002'").fetchone()
            control, event, held = f.db.execute(
                'SELECT id,event_id,expected_held_event_id FROM workflow_seq_controls WHERE new_visit_id=?',
                (visit['id'],)).fetchone()
            assert event == visit['predecessor_event_id']
            assert json.loads(heading.split(marker)[1]) == [dict(predecessor_visit_id=predecessor,
                control_id=control, control_event_id=event, action='retry', held_event_id=held,
                cause_kind='launch_failed_before_start', closure_kind='launch_failed_before_start')]
        rendered.append((sid, text))
        return text
    def owned(inv):
        if getattr(inv, 'workflow_dispatcher', None) is not dispatcher or inv.task.id != actual[1]:
            return prepare(inv)
        owner, = dispatcher._queue_live[task].values()
        assert dispatcher._queue_live[task][id(owner)] is owner
        assert owner['invocation'] is inv and owner['binding'] is None
        assert rendered == [(inv.session_id, inv.sequential_instruction)]
        assert inv.draft_request_key == fingerprint(dict(visit_id=visit['id'], invocation_id=inv.identity))
        owners.append(owner)
        store = inv.store
        held = store.held_uncommitted
        def read(key):
            caller = sys._getframe(1)
            if not hits and key == task and caller.f_code is TaskInvocation._prepare.__code__ and caller.f_locals['self'] is inv:
                assert not inv.journal_entered and not inv.reserve_entered and f.db.in_transaction
                hits.append(inv)
                raise fault
            return held(key)
        with pytest.MonkeyPatch.context() as inside:
            inside.setattr(store, 'held_uncommitted', read)
            return prepare(inv)
    retired = []
    def finished(identity, owner):
        assert identity == task and owners[0] is owner
        value = retire(identity, owner)
        retired.append(owner)
        return value
    try:
        with pytest.MonkeyPatch.context() as observer:
            observer.setattr(allowance, 'require_room', priced)
            observer.setattr(dispatcher, '_render_node_instruction', instruction)
            observer.setattr(TaskInvocation, 'prepare', owned)
            observer.setattr(dispatcher, 'queue_finished', finished)
            with pytest.raises(RuntimeError) as caught:
                await joined(dispatcher.queue_started, actual[1])
            assert caught.value is fault and not getattr(fault, '__notes__', [])
    finally:
        f.queue._queue.task_done()
    inv, = hits
    assert len(retired) == 1 and not dispatcher._queue_live.get(task)
    assert not inv.store.live_for_task(task) and not inv.move_reservation
    assert inv.sequential_failure_closed and inv.sequential_failure_settled
    assert task not in dispatcher._launch_failure_owners
    assert not f.db.execute('SELECT 1 FROM task_results WHERE task_id=?',(task,)).fetchone()
    assert f.db.execute('SELECT count(*) FROM workflow_seq_pending').fetchone()[0] == 1
    assert f.db.execute('SELECT count(*) FROM workflow_seq_inbox').fetchone()[0] == ordinal
    assert not f.org.sessions.count_active() and f.db.get_task(task).current_session_id is None
    assert f.db.get_task(task).status.value == 'pending'
    current = one_run(f)
    assert current['state'] == 'held' and current['cas'] == 2*ordinal-1
    assert current['event_count'] == 2*ordinal and current['recovery_count'] == ordinal-1
    visit = dict(f.db.execute('SELECT * FROM workflow_seq_visits WHERE task_id=?', (task,)).fetchone())
    assert not visit['selected'] and visit['result_id'] is None
    with f.db.coherent_read_view() as conn:
        proof = closed_proof(conn, current, visit, _ReadBudget())
        assert len(read_sequential_history(conn, expected_org_slug='scratch').run_ids) == 1
    assert proof['kind'] == 'launch_failed_before_start'
    disposition = json.loads(f.db.execute('SELECT payload FROM audit_log WHERE id=?', (proof['receipt_id'],)).fetchone()[0])
    assert disposition['invocation_id'] == inv.identity and disposition['prospective_session_id'] == inv.session_id
    assert disposition['boundary'] == 'before_reservation' and not disposition['preparation_digests']
    check_hold(before_hold,shared_rows(f.db),f,task,inv)
    assert_fifo(f, SOURCE_TASK)
    assert f.queue._queue.get_nowait() is f.puts[-1]
    f.queue._queue.task_done()
    assert_fifo(f)


def replay(f, reverse: bool) -> None:
    from runtime.workflows.sequential_initiator import consume_decision_uncommitted
    from runtime.workflows.sequential_refusals import HistoryRefusal
    from runtime.workflows.sequential_history import _bytes
    row = dict(f.db.execute('SELECT * FROM workflow_seq_consumption_receipts WHERE result_id=1').fetchone())
    args = {k:row[k] for k in ('initiator_task_id','principal','session_id','result_id')}
    raw = row['decision_bytes']
    def check(**changes):
        return consume_decision_uncommitted(conn, **(dict(args, decision=raw) | changes),
                                            apply=lambda: pytest.fail('replayed effect'))
    with f.db._lock:
        conn = f.db._conn
        f.db.execute('BEGIN IMMEDIATE')
        try:
            assert check() == row['receipt_bytes']
            cases = [('native_result_conflict', dict(principal='s3_other_manager')),
                     ('native_result_conflict', dict(session_id='wrong-session')),
                     ('native_result_conflict', dict(initiator_task_id='s5-parent')),
                     ('initiator_result_invalid', dict(result_id=0)),
                     ('initiator_decision_canonical', dict(decision=b' '+raw))]
            if reverse:
                body = json.loads(raw)
                assert len(body['workflows']) == 2
                body['workflows'].reverse()
                cases.append(('initiator_decision_conflict', dict(decision=_bytes(body))))
            for reason, change in cases:
                with pytest.raises(HistoryRefusal, match='^workflow_seq_'+reason+'$'):
                    check(**change)
            assert check() == row['receipt_bytes']
        finally:
            conn.rollback()
    assert f.db.execute('SELECT 1').fetchone()[0] == 1


def bind_source(f, sid: str) -> None:
    from runtime.models import (AuthorityPolicyV2SessionBinding, AUTHORITY_POLICY_V2_CONTRACT_ID,
        AUTHORITY_POLICY_V2_CONTRACT_VERSION, authority_policy_v2_contract_digest)
    selector = f.db.get_authority_selector('engineering')
    assert selector.selector_epoch == 1 and selector.v2_activation_id
    activation = f.db.get_authority_policy_v2_activation(selector.v2_activation_id)
    release = f.db.get_authority_policy_v2_release(activation.release_id)
    binding = AuthorityPolicyV2SessionBinding(team='engineering', root_task_id=SOURCE_TASK, manager_agent=MANAGER,
        manager_session_id=sid, selector_id=selector.selector_id, activation_epoch=selector.selector_epoch,
        release_id=release.release_id, policy_version=release.version, policy_digest=release.policy_digest,
        activation_id=selector.v2_activation_id, contract_id=AUTHORITY_POLICY_V2_CONTRACT_ID,
        contract_version=AUTHORITY_POLICY_V2_CONTRACT_VERSION, contract_digest=authority_policy_v2_contract_digest(),
        provider_id='synthetic', executor_kind='synthetic', model_id='synthetic')
    f.db.bind_authority_policy_v2_session(binding)
    f.coordinator.synchronize_all_dependencies()
    f.org.workflow_authority.publish_current(publisher='private-s6-v2-binding')
    assert f.db.get_authority_policy_v2_session_binding(root_task_id=SOURCE_TASK,
        manager_agent=MANAGER, manager_session_id=sid) == binding


def retry_attempt(f, sid: str, *, live: bool, prior=None):
    # Durable authentication alone does not prove uninterrupted ownership.
    with f.db._lock:
        row = f.db.get_latest_task_result(SOURCE_TASK, MANAGER, sid)
        assert row is not None and type(row['id']) is int and row['id'] > 1
        attempt = f.db.get_authority_policy_v2_attempt_for_result(row['id'])
        assert attempt is not None
        matches = (attempt.root_task_id, attempt.manager_agent, attempt.manager_session_id,
                   attempt.result_id, attempt.stage, attempt.finalization_state, attempt.refusal_code) == (
                       SOURCE_TASK, MANAGER, sid, row['id'], 'admitted', 'unfinalized', None)
        expected = {attempt.attempt_id:attempt.owner_attempt_id} if live else {}
        if (not matches or not attempt.owner_attempt_id or not attempt.origin_boot_id
                or (attempt.origin_boot_id == f.org.authority_v2_origin_boot_id) != live
                or f.db._v2_live_attempt_owners != expected or (prior is not None and attempt != prior)):
            raise AssertionError('retry attempt or owner mismatch')
        return attempt


def reopened_retry(f, original=None) -> None:
    sid = f.db.get_task(SOURCE_TASK).current_session_id
    if original is not None:
        previous, attempt = original
        if previous() is f.db or sid != attempt.manager_session_id:
            raise AssertionError('retry attachment was not replaced')
    else:
        attempt = None
    retry_attempt(f, sid, live=False, prior=attempt)


async def retry_source(f, *, lost: bool = False, refusal: str = ''):
    from weakref import ref
    from runtime.workflows.sequential_initiator import delivered_page, snapshot_delivery
    from runtime.workflows.sequential_control import parse_control
    from runtime.workflows.sequential_definition import SequentialContractError
    from runtime.workflows.sequential_refusals import HistoryRefusal
    from runtime.workflows.sequential_history import _bytes
    from runtime.orchestrator.orchestrator import completion_report_from_result_row
    from runtime.orchestrator.run_step import _consume_completion_report
    from runtime.daemon.routes.tasks import CompletionBody, _completion_v2_evidence
    from runtime.orchestrator.active_authority_policy import load_session_policy_binding

    run = one_run(f)
    sid = 'private-' + secrets.token_hex(12)
    original = shared_rows(f.db)
    source = f.db.get_task(SOURCE_TASK)
    assert source.assigned_agent == MANAGER and source.block_kind == 'delegated'
    async with f.org.db_lock:
        with f.db._lock, f.db._conn as conn:
            f.db.execute('BEGIN IMMEDIATE')
            f.db.update_task_uncommitted(SOURCE_TASK, current_session_id=sid, block_kind=None)
            page = snapshot_delivery(conn, SOURCE_TASK, MANAGER, sid)
    tracker = f.org.sessions
    tracker.set_active(SOURCE_TASK, MANAGER, sid, org_slug='scratch')
    assert tracker.get_context_by_session(sid) == ('scratch', SOURCE_TASK, MANAGER)
    assert not tracker.is_recovery_session(SOURCE_TASK, MANAGER, sid)
    publication = pytest.MonkeyPatch()
    try:
        await joined(bind_source, f, sid)
        with f.db.coherent_read_view() as conn:
            assert page == delivered_page(conn, SOURCE_TASK, MANAGER, sid)
        setup = shared_rows(f.db)
        operation_delta(original,setup,append=('workflow_seq_inbox_deliveries','authority_policy_v2_session_bindings',
            'workflow_publication_journals','audit_log'),mutable=('tasks','workflow_authority_pointers','sqlite_sequence'))
        assert len(setup['workflow_seq_inbox_deliveries']) == len(original['workflow_seq_inbox_deliveries'])+1
        assert len(setup['authority_policy_v2_session_bindings']) == len(original['authority_policy_v2_session_bindings'])+1
        assert [r for r in original['tasks'] if r[1]!=SOURCE_TASK] == [r for r in setup['tasks'] if r[1]!=SOURCE_TASK]
        assert f.db.get_task(SOURCE_TASK).current_session_id == sid
        notice, = page['notifications']
        if refusal == 'run_finished':
            assert (run['state'], run['cas'], run['held_event_id']) == ('finished', 2, None)
        elif refusal == 'exhausted':
            assert (run['state'], run['cas'], run['event_count']) == ('held', 3, 4)
            assert notice['event_sequence'] == 4 and notice['event_id'] == run['held_event_id']
            assert notice['node_id'] == 'draft' and notice['step_task_id'] == 'TASK-003'
        command = dict(format='workflow-sequential-control@2', action='retry', run_id=run['id'],
                       operation_key='private-'+secrets.token_hex(8), expected_cas=run['cas'],
                       expected_held_event_id=run['held_event_id'], reason='Private retry evidence')
        decision = dict(action='workflow_control', workflow=command,
                        consume_notifications=[] if refusal == 'run_finished' else [notice['notification_id']])
        body = dict(agent=MANAGER, session_id=sid, status='completed', confidence=80,
                    output_summary='Private retry evidence', decision=decision)
        with pytest.raises(SequentialContractError, match='^invalid_control$'):
            parse_control(_bytes({k:v for k,v in command.items() if k != 'operation_key'}))
        with pytest.raises(HistoryRefusal, match='^workflow_seq_control_not_canonical$'):
            parse_control(json.dumps(command).encode())
        parse_control(_bytes(command))
        bridge = f.db._workflow_continuation
        def snapshot():
            with f.db._lock:
                return typed(shared_rows(f.db)), dict(f.db._v2_live_attempt_owners)
        async def denied(reason, **changes):
            wrong = dict(decision, workflow=command | changes)
            model = CompletionBody(**dict(body, decision=wrong))
            binding = load_session_policy_binding(db=f.db, task_id=SOURCE_TASK, session_id=sid, agent_name=MANAGER)
            carrier, admission = _completion_v2_evidence(org=f.org, body=model, binding=binding, task_id=SOURCE_TASK)
            async with bridge.callback_admission(SOURCE_TASK, wrong, status='completed'):
                async with f.org.db_lock:
                    with bridge.writer_ownership(SOURCE_TASK), tracker.binding_lease(SOURCE_TASK, MANAGER):
                        before = snapshot()
                        with pytest.raises(SequentialContractError, match='^'+reason+'$'):
                            f.db.admit_task_completion_callback(task_id=SOURCE_TASK, agent=MANAGER, session_id=sid,
                                output_summary=body['output_summary'], confidence_score=80, status='completed',
                                waiting_on_job_ids=None, decision_json=_bytes(dict(wrong, _manager_self_evaluation=carrier)).decode(),
                                v2_admission=admission)
                        assert snapshot() == before
            with f.db._lock:
                assert not f.puts and not f.db._v2_live_attempt_owners
        if refusal:
            from runtime.workflows import sequential_control
            reduce = sequential_control.reduce_generic_control
            observed_refusals = []

            def observe_control(compiled, request, *, run, counters, limits):
                assert request.operation_key == command['operation_key']
                assert request.expected_cas == run['cas'] and request.expected_held_event_id == run['held_event_id']
                if refusal == 'exhausted':
                    assert run['held_node_id'] == 'draft' and run['hold_cause'] != 'revision_limit_exhausted'
                    node, = (n for n in compiled.definition.nodes if n.id == 'draft')
                    count = dict(counters.nodes)['draft']
                    assert (count.recoveries, node.limits.recoveries) == (1, 1)
                    assert (count.attempts, node.limits.attempts) == (2, 3)
                    assert (counters.recoveries, limits.max_recoveries) == (1, 2)
                    assert (count.revisions, dict(limits.node_revisions)['draft']) == (0, 2)
                    assert counters.visits == 2 < limits.max_visits == 16
                    assert counters.events < limits.max_events == 4096
                    assert run['event_count'] == 4
                try:
                    return reduce(compiled, request, run=run, counters=counters, limits=limits)
                except SequentialContractError as error:
                    observed_refusals.append(str(error))
                    raise

            with pytest.MonkeyPatch.context() as observation:
                observation.setattr(sequential_control, 'reduce_generic_control', observe_control)
                await denied(refusal)
            assert observed_refusals == [refusal]
            assert_fifo(f)
            assert f.db.get_task('TASK-004') is None
            return
        assert run['cas'] == 1 and run['held_event_id']
        await denied('held_event_conflict', expected_held_event_id=run['held_event_id'][::-1])
        await denied('control_cas_conflict', expected_cas=0)
        continuation = f.org.orchestrator._workflow_continuation
        trace = []
        def observe(owner, name):
            original = getattr(owner, name)
            def call(*args, **kwargs):
                trace.append((name,args,kwargs,len(f.puts)))
                value = original(*args, **kwargs)
                trace.append((name, value is True, value is None, len(f.puts)))
                return value
            publication.setattr(owner, name, call)
        observe(continuation, 'publish_result')
        if bridge is not continuation:
            observe(bridge, 'publish_result')
        observe(f.org.workflow_sequential_dispatch, 'notify_queued')
        observe(f.queue, 'enqueue_if_absent')
        calls = []
        admit = f.db.admit_task_completion_callback
        def observed(**kwargs):
            assert not trace and not f.puts and not f.db.in_transaction
            assert_fifo(f)
            with f.db._lock:
                if f.db._v2_live_attempt_owners or f.db.get_latest_task_result(SOURCE_TASK, MANAGER, sid):
                    raise AssertionError('retry owner or result before commit')
            result = admit(**kwargs)
            assert result is True and not f.db.in_transaction
            attempt = retry_attempt(f, sid, live=True)
            if kwargs['v2_admission']['origin_boot_id'] != attempt.origin_boot_id:
                raise AssertionError('retry admission boot mismatch')
            assert not trace and not f.puts
            assert_fifo(f)
            calls.append(attempt)
            return result
        with pytest.MonkeyPatch.context() as observer:
            observer.setattr(f.db, 'admit_task_completion_callback', observed)
            async with client(f) as api:
                response = await api.post('/api/v1/orgs/scratch/tasks/s3-source/completion', json=body)
                response.raise_for_status()
        attempt, = calls
        retry_attempt(f, sid, live=True, prior=attempt)
        assert not trace and not f.puts and not tracker.get_active(SOURCE_TASK, MANAGER)
        committed = shared_rows(f.db)
        additions = ('task_results','authority_policy_v2_attempts','workflow_seq_controls','workflow_seq_events',
                     'workflow_seq_consumption_receipts','workflow_seq_consumed_notifications','workflow_seq_visits',
                     'workflow_seq_assignments','workflow_seq_outbox','workflow_task_ownership','task_attribute_admissions')
        operation_delta(setup,committed,append=(*additions,'audit_log','task_pause_controls'),
                        mutable=('workflow_seq_pending','workflow_seq_runs','workflow_seq_node_counters',
                                 'tasks','sqlite_sequence'))
        for table in additions:
            assert len(committed[table]) == len(setup[table])+1, table
        assert len(committed['tasks']) == len(setup['tasks'])+1
        assert [r for r in setup['tasks'] if r[1]!=SOURCE_TASK] == [
            r for r in committed['tasks'] if r[1] not in (SOURCE_TASK,'TASK-003')]
        assert f.db.get_task(SOURCE_TASK).block_kind == 'delegated'
        assert f.db.get_task(SOURCE_TASK).current_session_id == sid
        assert committed['workflow_seq_node_counters'][0][-3:] == ('draft',2,0)
        assert_fifo(f)
        row = f.db.get_latest_task_result(SOURCE_TASK, MANAGER, sid)
        result = row['id']
        assert result == attempt.result_id
        assert f.db.execute('SELECT actor_result_id FROM workflow_seq_controls').fetchone()[0] == result
        receipt = f.db.execute('SELECT receipt_bytes FROM workflow_seq_consumption_receipts WHERE result_id=?',
                                 (result,)).fetchone()
        assert json.loads(receipt[0])['effects']['new_task_id'] == 'TASK-003'
        admitted_run = one_run(f)
        assert (admitted_run['cas'],admitted_run['event_count'],admitted_run['recovery_count']) == (2,3,1)
        successor = f.db.get_task('TASK-003')
        assert successor.parent_task_id == 'TASK-001' and successor.assigned_agent == 's3_author'
        assert successor.status.value == 'pending' and successor.current_session_id is None
        assert f.db.execute('SELECT count(*) FROM workflow_seq_pending').fetchone()[0] == 0
        assert f.db.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == 1
        assert f.db.execute('SELECT count(*) FROM workflow_seq_inbox_deliveries').fetchone()[0] == 1
        assert f.db.execute("SELECT count(*) FROM workflow_seq_outbox WHERE kind='visit_queued' AND task_id='TASK-003'").fetchone()[0] == 1
        original = ref(f.db), attempt
        retry_attempt(f, sid, live=True, prior=attempt)
        assert not trace and not f.puts
        if lost:
            return original
        report = completion_report_from_result_row(SOURCE_TASK, row, fallback_agent=MANAGER)
        assert report.decision.action == 'workflow_control' and report.confidence == 80
        assert report.task_id == SOURCE_TASK and report.agent == MANAGER and report.status == 'completed'
        # Result 1 also differs materially. A false return alone would mask
        # admission against its old session followed by a projection mismatch.
        with f.db.coherent_read_view():
            receipts = f.db.execute(
                'SELECT c.result_id,c.initiator_task_id,c.principal,c.session_id,r.session_id '
                'FROM workflow_seq_consumption_receipts c JOIN task_results r ON r.id=c.result_id '
                'WHERE c.result_id IN (1,?) ORDER BY c.result_id', (result,)).fetchall()
            if (len(receipts) != 2 or tuple(receipts[0][:3]) != (1,SOURCE_TASK,MANAGER)
                    or not receipts[0][3] or receipts[0][3] != receipts[0][4] or receipts[0][3] == sid
                    or tuple(receipts[1]) != (result,SOURCE_TASK,MANAGER,sid,sid)):
                raise AssertionError('retry receipt identities')
            persisted = f.db._v2_completion_material_projection_from_row(
                f.db.execute('SELECT * FROM task_results WHERE id=?', (result,)).fetchone())
        assert persisted is not None and persisted['confidence'] == 80
        admitted = continuation.admitted_result
        binds = f.db.authority_policy_v2_decision_result_report_binds
        equal = f.db._v2_json_type_sensitive_equal
        def verified(task, result_id, report):
            if ((task.id, task.assigned_agent, task.current_session_id) != (SOURCE_TASK,MANAGER,sid)
                    or type(result_id) is not int or result_id != identity or report is not supplied):
                raise AssertionError('retry bridge arguments')
            checks.append('admitted')
            match = f.db.execute(
                'SELECT result_id FROM workflow_seq_consumption_receipts WHERE result_id=? '
                'AND initiator_task_id=? AND principal=? AND session_id=?',
                (result_id, task.id, task.assigned_agent, task.current_session_id)).fetchall()
            if [row[0] for row in match] != ([result] if identity == result else []):
                raise AssertionError('retry current-session lookup')
            retry_attempt(f, sid, live=True, prior=attempt)
            value = admitted(task, result_id, report)
            retry_attempt(f, sid, live=True, prior=attempt)
            assert type(value) is bool
            checks.append(('admitted',value))
            return value

        def compared(left, right):
            if not equal(left,persisted) or not equal(right,projection):
                raise AssertionError('retry material inputs')
            checks.append('equal')
            value = equal(left,right)
            assert type(value) is bool
            checks.append(('equal',value))
            return value

        def binding(*, root_task_id, spending_result_id, report):
            if (root_task_id != SOURCE_TASK or type(spending_result_id) is not int
                    or spending_result_id != identity or report is not supplied):
                raise AssertionError('retry comparison arguments')
            checks.append('binds')
            with pytest.MonkeyPatch.context() as material:
                material.setattr(f.db, '_v2_json_type_sensitive_equal', compared)
                value = binds(root_task_id=root_task_id, spending_result_id=spending_result_id, report=report)
            assert type(value) is bool
            checks.append(('binds',value))
            return value

        with pytest.MonkeyPatch.context() as observer:
            observer.setattr(continuation, 'admitted_result', verified)
            observer.setattr(f.db, 'authority_policy_v2_decision_result_report_binds', binding)
            before = snapshot()
            for supplied, identity, ok in ((report.model_copy(update={'confidence':79}),result,False),
                                            (report,1,False), (report,result,True)):
                projection = f.db._v2_completion_material_projection_from_report(supplied)
                if not equal(projection,dict(persisted,confidence=79 if supplied is not report else 80)):
                    raise AssertionError('retry confidence twin')
                checks = []
                comparison = ['binds','equal',('equal',ok),('binds',ok)] if identity == result else []
                assert not f.db.in_transaction
                assert await joined(_consume_completion_report, f.org.orchestrator, SOURCE_TASK, supplied,
                                    result_row_id=identity) is None
                retry_attempt(f, sid, live=True, prior=attempt)
                assert checks == ['admitted',*comparison,('admitted',ok)] and snapshot() == before
                if not ok:
                    assert not f.puts and not trace
                    assert_fifo(f)
        # A losing bounded enqueue can hide behind the same pending item.
        # Require the raw loop insertion inside the sole winning call.
        expected = [
            ('publish_result',(result,SOURCE_TASK),{},0),
            ('notify_queued',('TASK-003',f.queue),{},0),
            ('enqueue_if_absent',('scratch','TASK-003'),{},0),
            ('enqueue_if_absent',True,False,1),
            ('notify_queued',True,False,1),
            ('publish_result',False,True,1),
        ]
        assert trace == expected and trace[1][1][1] is f.queue
        assert f.puts == [('scratch','TASK-003',None)]
        await fail_before_reservation(f, 'TASK-003', 2)
        retry_attempt(f, sid, live=True, prior=attempt)
        assert trace == expected + [
            ('enqueue_if_absent',('scratch',SOURCE_TASK),{},1),
            ('enqueue_if_absent',True,False,2),
        ]
        assert f.puts == [('scratch','TASK-003',None),('scratch',SOURCE_TASK,None)]
        return original
    finally:
        publication.undo()
        tracker.clear_if_active_session(SOURCE_TASK, MANAGER, sid)


def client(f):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=f.app), base_url='http://test',
                             headers=f.auth, trust_env=False)


def bootstrap(root: Path, agent: str, *, reflection: bool) -> None:
    from runtime.orchestrator.context_builder import ContextBuilder
    from runtime.orchestrator.agent_def import parse_agent_file
    settings = Settings(project_root=SOURCE)
    definition = parse_agent_file(root / 'org/agents' / (agent+'.md'))
    ws = root / 'workspaces' / agent
    # Only imported managers lack a native enrollment in this attachment.
    if agent == 'manager' and not ws.exists():
        ContextBuilder(settings, OrgPaths(root), slug=root.name).ensure_workspace_ready(
            ws, agent, definition.system_prompt, provider=definition.executor)
    check_instructions(ws, reflection)
    specs = materialize_workspace_skills(ws, settings, slug=root.name, context='bootstrap',
        provider=definition.executor, agent_name=agent, team=definition.team,
        skills_root=SOURCE / 'runtime/skills', org_root=root)
    assert specs
    validate_workspace_skills_integrity(ws, specs, settings=settings, agent_name=agent)
    check_packages(ws, root.parents[2]/'store', reflection=reflection)


def check_instructions(ws: Path, reflection: bool) -> bytes:
    from runtime.infrastructure.learnings_store import MemoryStore
    from runtime.orchestrator.agent_def import parse_agent_file
    from runtime.orchestrator.workspace_adapters import ClaudeWorkspaceAdapter
    from tests.helpers.identity_rename.work import read
    root, agent = ws.parent.parent, ws.name
    assert ws.resolve(strict=True) == ws
    definition = parse_agent_file(root/'org/agents'/(agent+'.md'))
    prompt = ('Synthetic worker.' if agent == 'retired' else
              'Synthetic manager.' if reflection else f'You are {agent}.')
    assert (definition.name, definition.executor, definition.system_prompt.strip()) == (agent,'claude',prompt)
    assert not definition.repos and definition.team == 'engineering'
    memory = ws/'memory'
    assert memory.is_dir() and memory.resolve() == memory and not MemoryStore(memory).list_entries(for_bootstrap=True)
    adapter = ClaudeWorkspaceAdapter(Settings(project_root=SOURCE), OrgPaths(root), slug=root.name)
    expected = adapter.render_claude_md(ws, agent, prompt).encode()
    assert expected.startswith(f'# Agent: {agent}\n\n## System Prompt\n\n{prompt}\n'.encode())
    assert b'.claude/skills/start-task/' in expected and b'memory/_index.md' in expected
    assert read(ws/'AGENTS.md') == expected and os.readlink(ws/'CLAUDE.md') == 'AGENTS.md'
    return expected


def check_packages(ws: Path, store: Path, *, reflection: bool = False) -> None:
    from tests.helpers.identity_rename import controls, work
    expected = check_instructions(ws, reflection)
    actual = {'AGENTS.md':work.read(ws/'AGENTS.md'), 'CLAUDE.md':os.readlink(ws/'CLAUDE.md')}
    names = 'dream jobs org-secrets start-task thread todos workflows workspace-cleanup'.split()
    if reflection:
        names.append('reflection')
    packages, rows = {}, []
    assert store.resolve(strict=True) == store
    for name in names:
        version = '1.0.0' if name == 'reflection' else 'system'
        directory = store/name/version
        target, = directory.iterdir()
        assert target.resolve(strict=True) == target
        files = [(str(p.relative_to(target)),work.read(p)) for p in sorted(target.rglob('*')) if p.is_file()]
        checksum = digest(b''.join(k.encode()+b'\0'+v+b'\0' for k,v in files))
        assert target.name == checksum[:16]
        rows.append([name, version, checksum, len(files), sum(len(v) for k,v in files)])
        packages[name] = dict(version=version, package=checksum,
                              target=os.path.relpath(target, ws/'.agents/skills'))
    assert fingerprint(rows) == (
        '5a166b420dc5397611db49d4c99e4a6053989c7d7b777d66bd4796f657f72db2' if reflection else
        '7397f9a862f0706f3ab393133a25ec2dbe5b41966709dd3b94382b11eff8e10f')
    for parent in ('.agents','.claude'):
        directory = ws/parent/'skills'
        assert directory.resolve(strict=True) == directory
        actual[parent] = {}
        for link in directory.iterdir():
            target = link.resolve(strict=True)
            assert target.is_relative_to(store) and target.parent.parent.name == link.name
            files = [(str(p.relative_to(target)),work.read(p)) for p in sorted(target.rglob('*')) if p.is_file()]
            checksum = digest(b''.join(k.encode()+b'\0'+v+b'\0' for k,v in files))
            actual[parent][link.name] = dict(version=target.parent.name,package=checksum,target=os.readlink(link))
    work.workspace_inventory(actual, expected, packages)
    if ws.name == 'manager':
        controls.workspace_controls(expected, packages)


async def rename(api, agent, label, revision, lifecycle):
    response = await api.put(BASE+f'/agents/{agent}/addressable-name',
                             json=dict(addressable_name=label, expected_name_revision=revision))
    data = response.raise_for_status().json()
    assert (data['canonical_id'],data['name_revision'],data['addressable_name'],data['lifecycle']) == (
        agent,revision+1,label,lifecycle)


async def retirement(f, api, *, reflection: bool = False) -> None:
    from tests.helpers.identity_rename.work import enrolled_instructions
    body = dict(name='retired', team='engineering', role='worker', executor='claude',
                description='Synthetic worker', system_prompt='Synthetic worker.')
    created = (await api.post(BASE+'/agents', json=body)).raise_for_status().json()
    assert created['canonical_id'] == created['addressable_name'] == 'retired'
    org = f.org.root
    workspace = org / 'workspaces/retired'
    enrolled = enrolled_instructions(workspace)
    assert enrolled == check_instructions(workspace, reflection)
    bootstrap(org, 'retired', reflection=reflection)
    check_packages(workspace, org.parents[2] / 'store', reflection=reflection)
    assert f.org.teams.all_agents().count('retired') == 1
    assert shared_rows(f.db)['identity_name_owners'][-1][2:] == ('retired','active','retired',1)
    definition = (org / 'org/agents/retired.md').read_bytes()
    archived = inventory(workspace, boundary=org.parents[2])
    result = (await api.post(BASE+'/agents/retired/retire')).raise_for_status().json()
    assert result['status'] == 'terminated' and not result['team_retired']
    assert not workspace.exists() and not (org / 'org/agents/retired.md').exists()
    assert (org / 'org/agents/_terminated/retired.md').read_bytes() == definition
    assert inventory(org / 'workspaces/_terminated/retired', inert=True) == archived
    assert shared_rows(f.db)['identity_name_owners'][-1][2:] == ('retired','terminated','retired',2)
    await rename(api, 'retired', 'Rowan', 2, 'terminated')
    refused = await api.post(BASE+'/agents', json=body)
    assert refused.status_code == 409 and refused.json()['detail']['code'] == 'agent_exists'
    assert f.db.execute("SELECT count(*) FROM audit_log WHERE action='agent_managed' AND task_id='founder'").fetchone()[0] == 2
    assert 'retired' not in f.org.teams.all_agents()
    assert inventory(org / 'workspaces/_terminated/retired', inert=True) == archived


async def business_case(base: Path, role: str, slugs: tuple, expected: dict | None):
    with attachment(base, slugs, expected=expected, fresh=role in ('task','web-v1')) as f:
        if role in WORKFLOWS:
            replay(f, role == 'order')
            if role == 'eligible':
                await joined(f.org.orchestrator._workflow_continuation.rediscover, queue=f.queue, diagnostics=False)
                await fail_before_reservation(f, 'TASK-002', 1)
            elif role == 'spent':
                return await retry_source(f)
            return
        initial = shared_rows(f.db)
        for org in f.state.orgs.values():
            check_identity(org,role,shared_rows(org.db),initial=True)
        if role in ('before','absent','returned','edited'):
            bootstrap(f.org.root, 'manager', reflection=True)
        async with client(f) as api:
            if role == 'edited':
                await rename(api,'waiting','Willow',1,'pending')
                await retirement(f, api, reflection=True)
                for context in ('lookup','task_owner','thread_recipient'):
                    results = (await api.post(BASE+'/identities/resolve',json=dict(context=context,
                        addresses=['waiting','Willow','retired','Rowan','chosen','Amber','plain']))).raise_for_status().json()
                    ordinary = 'resolved' if context == 'lookup' else 'ineligible_identity'
                    assert [r['status'] for r in results['resolutions']] == [ordinary]*4 + [
                        'former_name','former_name','unknown_identity']
                for agent in ('plain','chosen','unknown'):
                    response = await api.put(BASE+f'/agents/{agent}/addressable-name',
                                             json=dict(addressable_name='Other', expected_name_revision=1))
                    assert response.status_code == 404
                for agent in ('waiting','retired','plain'):
                    refused = await api.post(BASE+'/tasks',json=dict(owner=agent,brief='Refused'))
                    assert refused.status_code == 400 and refused.json()['detail']['code'] == 'unknown_owner'
                assert not f.puts
            if role in ('task','web-v1'):
                if role == 'task':
                    result = (await api.post(BASE+'/tasks',json=dict(owner=A,team='engineering',
                        brief='Literal Sam',attributes={},attachments=[]))).raise_for_status().json()
                    assert result['task_id'] == 'TASK-001' and f.puts == [('alpha','TASK-001',None)]
                    before = shared_rows(f.db)
                else:
                    beta = shared_rows(f.state.orgs['beta'].db)
                    await retirement(f, api)
                for rev,label in enumerate(('Sam',NEW),1):
                    await rename(api,A,label,rev,'active')
                    if role == 'task':
                        for target in dict.fromkeys(('Sam',label)):
                            denied = await api.post(BASE+'/tasks',json=dict(owner=target,brief='Refused'))
                            assert denied.status_code == 400 and denied.json()['detail']['code'] == 'unknown_owner'
                if role == 'task':
                    current = shared_rows(f.db)
                    assert all(current[k] == before[k] for k in ('tasks','task_results','workflow_task_ownership','task_attribute_admissions'))
                    assert f.puts == [('alpha','TASK-001',None)] and f.queue._queue.get_nowait() is f.puts[0]
                    f.queue._queue.task_done()
                else:
                    for agent in ('zo','wellness'):
                        await rename(api,agent,agent.title(),1,'active')
                    assert f.db.execute("SELECT count(*) FROM audit_log WHERE action='identity_name_changed'").fetchone()[0] == 5
                    assert shared_rows(f.state.orgs['beta'].db) == beta and not f.puts
                    for org in f.state.orgs.values():
                        contents = shared_rows(org.db)
                        assert not any(contents[k] for k in ('tasks','task_results','threads','thread_messages',
                            'thread_participants','thread_invocations','thread_reply_delivery_state','thread_reply_exchange',
                            'workflow_seq_runs','jobs','task_thread_links'))
            await identity_reads(f, role)
            final = shared_rows(f.db)
            if role in ('before','absent','returned'):
                assert typed(final) == typed(initial)
            elif role=='task':
                operation_delta(initial,final,append=('audit_log','tasks','workflow_task_ownership','task_attribute_admissions'),
                    mutable=('identity_name_owners','identity_name_claims','sqlite_sequence'))
            else:
                operation_delta(initial,final,append=('audit_log','workflow_publication_journals'),
                    mutable=('identity_name_owners','identity_name_claims','sqlite_sequence','workflow_authority_pointers'))
                assert len(final['workflow_publication_journals']) == len(initial['workflow_publication_journals'])+2
                for i,journal in enumerate(final['workflow_publication_journals'],1):
                    assert journal[0] == i and journal[2:5] == ('org/alpha',i,i-1)
                    assert digest(journal[5]) == journal[6] and journal[10] == 'cache_installed'
                assert (f.org.root/'org/.workflow-authority.json').read_bytes() == journal[5]
                assert final['workflow_authority_pointers'] == [(1,'org/alpha',i,journal[1],journal[6],'ready',0)]
            for org in f.state.orgs.values():
                org.workflow_authority.verify_admission_ready()
                check_identity(org,role,shared_rows(org.db))
            if role == 'web-v1':
                assert typed(shared_rows(f.state.orgs['beta'].db)) == typed(beta)


def duplicate(source: Path, target: Path, seal: dict) -> None:
    assert inventory(source) == seal and not target.exists() and not target.is_symlink()
    shutil.copytree(source, target, symlinks=True)
    assert inventory(target) == seal == inventory(source)
    if source != SEALED:
        from tests.helpers.identity_rename.work import capacity
        capacity()


def role_path(role):
    assert role in ROLES
    if role == 'web-v1':
        return ROOT / 'web/sealed'
    if role == 'delivery':
        return SEALED
    return ROOT / 'history' / role / 'sealed'


def role_slugs(role):
    return ORGS if role in ROLES[-2:] else ('scratch',) if role in WORKFLOWS else ('alpha',)


def attest_role(path: Path, role: str) -> dict:
    from runtime.identities.schema import validate_names
    from tests.helpers.identity_rename import work
    orgs = path / 'runtime/orgs'
    assert {p.name for p in orgs.iterdir()} == set(role_slugs(role))
    result = {}
    for slug in role_slugs(role):
        root = orgs / slug
        db = OrgPaths(root).db_path
        assert not Path(str(db)+'-journal').exists()
        wal = Path(str(db)+'-wal')
        assert not wal.exists() or wal.stat().st_size == 0
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro&immutable=1', uri=True)) as conn:
            assert validate_names(conn, org_slug=slug) == 1
            if role in WORKFLOWS:
                from runtime.workflows.sequential_history import read_sequential_history
                conn.execute('BEGIN')
                history = read_sequential_history(conn, expected_org_slug=slug)
                assert len(history.run_ids) == (2 if role == 'order' else 1)
        if role not in WORKFLOWS:
            agents = ('manager',) if role in HISTORY[:4] else ROSTER
            if role == 'web-v1':
                agents = (*agents, 'zo','wellness','x','k')
            assert {p.stem for p in (root/'org/agents').glob('*.md')} == set(agents)
            for agent in agents:
                check_packages(root/'workspaces'/agent, path/'store', reflection=role in HISTORY[:4])
        result[slug] = fingerprint(typed(work.immutable(db)))
    tree = inventory(path)
    assert len(tree) <= 8000
    return dict(tree=fingerprint(tree), orgs=result)


async def recovery(base: Path, task: str, original=None) -> None:
    from runtime.daemon.__main__ import discover_completed_workflow_handoffs
    from runtime.workflows.sequential_settlement import _page, logger, sweep_sequential
    import logging
    import io
    with attachment(base, ('scratch',)) as f:
        assert_fifo(f)
        if task == 'TASK-003':
            assert original is not None
        if original is not None:
            reopened_retry(f, original)
        before = typed(shared_rows(f.db))
        run = one_run(f)
        if task == SOURCE_TASK:
            assert run['state'] != 'running'
            assert _page(f.org, '') == ([], False)
            visits = list(f.db.execute('SELECT task_id FROM workflow_seq_visits'))
            assert visits
            for (visit,) in visits:
                assert visit != task
                assert f.org.workflow_sequential_dispatch.notify_queued(visit, f.queue) is False
                assert_fifo(f)
                assert not f.puts
        log = io.StringIO()
        handler = logging.StreamHandler(log)
        logger.addHandler(handler)
        try:
            await discover_completed_workflow_handoffs(f.state)
            assert typed(shared_rows(f.db)) == before
            assert_fifo(f)
            assert not f.puts
            for count in (1,2):
                for _ in range(2):
                    if count == 1:
                        await joined(f.org.orchestrator._workflow_continuation.rediscover,
                                     queue=f.queue, diagnostics=False)
                    else:
                        await sweep_sequential(f.org, f.queue)
                    assert typed(shared_rows(f.db)) == before
                    assert_fifo(f, task)
                    assert f.puts == [('scratch',task,None)] * count
                assert f.queue._queue.get_nowait() is f.puts[-1]
                f.queue._queue.task_done()
                assert_fifo(f)
            assert not any(reason in log.getvalue() for reason in
                           ('sweep_failed','publication_failed','observation_incomplete','initiator_unavailable'))
            if task == SOURCE_TASK:
                assert _page(f.org, '') == ([], False)
            if original is not None:
                reopened_retry(f, original)
        finally:
            logger.removeHandler(handler)


async def collision(base: Path) -> None:
    from runtime.infrastructure.producer_admission import NativeWriterLifecycle
    with attachment(base, ('alpha',)) as f:
        async with client(f) as api:
            prior = shared_rows(f.db)
            f.org.workflow_authority.ensure_authority_selector(
                team='engineering', publisher='daemon-state-load:selector-initialization')
            writer_delta(prior,shared_rows(f.db),'daemon-state-load:selector-initialization')
            await rename(api, 'waiting', 'Plain', 1, 'pending')
            before = shared_rows(f.db)
            assert (7,'plain','agent','waiting',0,1) in before['identity_name_claims']
            assert (3,'agent','plain','absent',None,2) in before['identity_name_owners']
            assert len(before['audit_log']) == 33
            files = inventory(f.org.root / 'org')
            task = f.db.get_task('TASK-001')
            assert task.assigned_agent == 'manager' and task.status.value == 'in_progress'
            sid = task.current_session_id
            tracker = f.org.sessions
            tracker.set_active(task.id, 'manager', sid, org_slug='alpha')
            try:
                response = await api.post(BASE+'/agents/manage', json=dict(
                    task_id=task.id, session_id=sid, action='enroll', name='plain', target_team='engineering',
                    description='plain', system_prompt='Synthetic worker.', executor='claude', repos={}, allow_rules=[]))
            finally:
                tracker.clear_if_active_session(task.id, 'manager', sid)
            assert response.status_code == 409
            assert response.json() == {'detail': {'code':'identity_name_unavailable','name':'plain'}}
            assert inventory(f.org.root / 'org') == files and not f.puts
            after = shared_rows(f.db)
            assert {k for k in before if before[k] != after[k]} == {'audit_log','sqlite_sequence'}
            assert after['audit_log'][:33] == before['audit_log']
            assert after['sqlite_sequence'] == [(i,k,35 if k == 'audit_log' else n)
                                                   for i,k,n in before['sqlite_sequence']]
            pair = []
            for i, (rowid, key, scope, actor, action, raw, _) in enumerate(after['audit_log'][33:], 34):
                record = NativeWriterLifecycle.model_validate_json(raw, strict=True)
                assert rowid == key == i and scope == 'config:team-move-writer:'+record.writer_id
                assert (actor, action) == ('native_writer','team_move_native_writer')
                assert (record.org_slug, record.publisher) == ('alpha','manage_agent_enroll')
                assert (record.agents, record.teams) == (('plain',), ('engineering',))
                pair.append(record)
            opened, closed = pair
            assert opened.state == 'active' and closed == opened.model_copy(update={'state':'settled'})


def witness_role(path: Path, role: str, operation: str) -> list:
    """Observe the closed working original independently before relocation."""
    from tests.helpers.identity_rename import work
    physical, logical = {}, {}
    for slug in role_slugs(role):
        db = OrgPaths(path/'runtime/orgs'/slug).db_path
        physical[slug] = digest(work.read(db))
        logical[slug] = fingerprint(typed(work.immutable(db)))
    return [role, operation, physical, logical]


async def history_source(observations: list) -> list:
    from tests.helpers.identity_rename import work
    from tests.helpers.identity_rename import controls
    (ROOT / 'originals').mkdir(mode=0o700)
    # Exercise the same closed resolver under the guarded, offline interpreter
    # before any history attaches. The inert files never enter the live vector.
    fixture = ROOT/'originals/interfaces'
    fixture.mkdir(mode=0o700)
    import tempfile
    with tempfile.TemporaryDirectory(dir=fixture) as scratch:
        controls.interfaces(Path(scratch),controls.prefixes())
        work.capacity()
    work.capacity()
    pending = work.pending_files(work.read(work.PENDING))
    workflows = work.workflow_inputs()
    results = []
    for role in ROLES[:-1]:
        seal = role_path(role)
        seal.parent.mkdir(parents=True)
        base = seal.parent / 'working'
        slugs = role_slugs(role)
        expected = None
        work.capacity()
        if role == 'spent':
            eligible = role_path('eligible')
            duplicate(eligible, base, inventory(eligible))
        elif role in WORKFLOWS:
            runtime = RuntimeDir.init(base / 'runtime')
            name = {'eligible':'queued','order':'held'}.get(role,role)
            expected = workflow_copy(runtime.orgs_dir / 'scratch', name, workflows[name])
        elif role in ('task','web-v1'):
            with pytest.MonkeyPatch.context() as local:
                local.setenv('HAPPYRANCH_CANONICAL_STORE_ROOT', str(base / 'store'))
                provision(base, slugs, web=role == 'web-v1')
        else:
            runtime = RuntimeDir.init(base / 'runtime')
            name = 'absent' if role == 'edited' else role
            expected = work.restore_pending(runtime.orgs_dir / 'alpha', name, *pending[name])
            if role == 'absent':
                twin = seal.parent / 'collision'
                duplicate(base, twin, inventory(base))
                await collision(twin)
        original = await business_case(base, role, slugs, expected)
        operations = dict(before='capture-before', absent='reject-two', returned='return-two',
                          edited='Willow-retire-Rowan', task='task-Sam-Cedar', complete='finished',
                          cancelled='cancelled', eligible='hold-first', spent='retry-hold',
                          order='mixed-order', **{'web-v1':'five-renames'})
        observations.append(witness_role(base, role, operations[role]))
        sealed = attest_role(base, role)
        base.rename(seal)
        assert attest_role(seal, role) == sealed
        results.append([role, sealed])
        if role in ('complete','cancelled','eligible','spent'):
            control = seal.parent / 'control'
            duplicate(seal, control, inventory(seal))
            with attachment(control, slugs) as f:
                if role == 'eligible':
                    lost = await retry_source(f, lost=True)
                else:
                    if role == 'spent':
                        assert original is not None
                        reopened_retry(f, original)
                    await retry_source(f, refusal='exhausted' if role == 'spent' else 'run_finished')
            if role == 'eligible':
                await recovery(control, 'TASK-003', lost)
            cold = seal.parent / 'cold'
            duplicate(seal, cold, inventory(seal))
            await recovery(cold, SOURCE_TASK, original)
            assert attest_role(seal, role) == sealed
        work.capacity()
    return results


async def read_history(seals):
    for role, expected in seals[:-1]:
        sealed = role_path(role)
        duplicate(sealed, sealed.parent / 'reader', inventory(sealed))
        path = sealed.parent / 'reader'
        assert attest_role(path, role) == expected
        with attachment(path, role_slugs(role)) as f:
            if role == 'spent':
                reopened_retry(f)
            if role in WORKFLOWS:
                replay(f, role == 'order')
            for org in f.state.orgs.values():
                org.workflow_authority.verify_admission_ready()
                contents = shared_rows(org.db)
                assert fingerprint(typed(contents)) == expected['orgs'][org.slug]
                if role not in WORKFLOWS:
                    check_identity(org,role,contents)
        assert attest_role(path, role) == expected == attest_role(sealed, role)
        if role in ('web-v1','returned','edited'):
            with attachment(path, role_slugs(role)) as f:
                await identity_reads(f, role)
                for org in f.state.orgs.values():
                    check_identity(org,role,shared_rows(org.db))
                    if org.slug == 'beta':
                        assert fingerprint(typed(shared_rows(org.db))) == expected['orgs']['beta']
        if role == 'eligible':
            with attachment(path, ('scratch',)) as f:
                original = await retry_source(f)
            with attachment(path, ('scratch',)) as f:
                assert original is not None
                reopened_retry(f, original)
                await retry_source(f, refusal='exhausted')
        elif role in ('spent','complete','cancelled'):
            with attachment(path, ('scratch',)) as f:
                await retry_source(f, refusal='exhausted' if role == 'spent' else 'run_finished')
        assert attest_role(sealed, role) == expected



def diagnostic(path: Path, slug: str, cause: str | None = None) -> None:
    from runtime.identities.schema import NamingError, preflight, validate_names
    assert path.is_file() and path.resolve(strict=True) == path
    original = digest(path.read_bytes())
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=0)) as db:
        db.execute('PRAGMA query_only=ON')
        assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        if cause:
            with pytest.raises(NamingError, match='^'+cause+'$'):
                validate_names(db, org_slug=slug)
        else:
            assert validate_names(db, org_slug=slug) == 1
            assert db.execute('SELECT * FROM identity_name_schema').fetchall() == [(1,1,slug)]
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
    assert preflight(path, org_slug=slug) == ('naming_preflight_unavailable' if cause else None)
    assert digest(path.read_bytes()) == original


def diagnostic_controls(path: Path) -> None:
    from runtime.identities.schema import preflight
    assert preflight(path, org_slug='alpha') is None and not path.exists()
    with pytest.raises(AssertionError):
        diagnostic(path, 'alpha')
    with closing(sqlite3.connect(path)) as conn:
        conn.execute('CREATE TABLE identity_name_schema(singleton INTEGER)')
    diagnostic(path, 'alpha', 'naming_schema_layout_mismatch')
    beta = database('beta')
    diagnostic(beta,'alpha','naming_schema_marker_mismatch')
    diagnostic(beta,'beta')
    diagnostic(database(),'alpha')
    with pytest.raises(ValueError, match='^diagnostic version$'):
        diagnostic_version(database(), 2)


def returning_reader() -> None:
    from tests.helpers.identity_rename import work
    root = work.stage_dir(5)
    cert = work.diagnostic_inputs()
    assert not witness_file().exists() and not runtimes.load().registered
    for name in ('v1','v2','twin'):
        path = root / (name+'.db')
        assert digest(work.read(path)) == cert[name]
        assert not any(Path(str(path)+suffix).exists() for suffix in ('-wal','-shm','-journal'))
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
            assert db.execute('PRAGMA journal_mode').fetchone() == ('delete',)
        diagnostic_version(path, 1 if name == 'v1' else 2)
        if name == 'twin':
            os.close(os.open(path,os.O_RDWR|os.O_NOFOLLOW))
            sibling = root/'write-probe'
            sibling.touch(exist_ok=False)
            sibling.unlink()
        diagnostic(path,'alpha',None if name == 'v1' else 'naming_schema_layout_mismatch')
        assert digest(work.read(path)) == cert[name]
        assert not any(Path(str(path)+suffix).exists() for suffix in ('-wal','-shm','-journal'))
    assert not witness_file().exists() and not runtimes.load().registered



def no_effects():
    from scripts.workflow_pin_history_cases import rows
    from tests.helpers.identity_rename.work import history_digest
    result = []
    for slug in ORGS:
        with closing(observe(slug)) as db:
            data = rows(db)
            selected = {k:v for k,v in data.items() if k.startswith(('thread','attachment','identity_name'))
                        or k in ('tasks','task_results','sqlite_sequence','audit_log')}
            if slug == 'alpha':
                audits = selected.pop('audit_log')
                sequence = selected['sqlite_sequence']
                selected['sqlite_sequence'] = tuple(r for r in sequence if r[1] != 'audit_log')
                audit_seq, = [r[2] for r in sequence if r[1] == 'audit_log']
            result.append(history_digest(selected))
        org = RUNTIME / 'orgs' / slug
        for name in ('org','threads','attachments'):
            folder = org/name
            if folder.exists():
                result.append(fingerprint(inventory(folder, boundary=LIVE)))
    return (result, digest(witness_file().read_bytes())), audits, audit_seq


def deny_without_effects(call, code, cause, field):
    before, prior, seq = no_effects()
    response = call()
    assert response.status_code == code and response.json()['detail'][field] == cause
    after, audits, next_seq = no_effects()
    assert before == after and audits[:len(prior)] == prior
    if cause in ('stale_identity_revision','identity_name_unavailable'):
        # The no-effect validation still owns a real durable writer interval.
        from runtime.infrastructure.producer_admission import NativeWriterLifecycle
        assert next_seq == seq + 2
        pair = []
        for offset, row in enumerate(audits[len(prior):], 1):
            rowid, identity, scope, actor, action, payload, _ = row
            assert rowid == identity == seq + offset
            value = NativeWriterLifecycle.model_validate_json(payload, strict=True)
            assert (scope,actor,action) == ('config:team-move-writer:'+value.writer_id,
                                           'native_writer','team_move_native_writer')
            assert value.org_slug == 'alpha' and value.publisher == 'identity_name_changed'
            pair.append(value)
        opened, closed = pair
        assert opened.state == 'active' and closed == opened.model_copy(update={'state':'settled'})
    else:
        assert next_seq == seq and audits == prior


def test_v1_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers.identity_rename import work
    role = work.enter('test_v1_source', guard.manifest()['revision'])
    assert role in ('S-produce-qualification','S-produce-transfer')
    assert tuple(ROLES) == work.ROLES
    record = isolated(tmp_path, monkeypatch)
    assert not LIVE.exists() and not SEALED.exists()
    for code in (0, 19):
        probe = subprocess.run(['uv', 'run', 'python', '-c',
                                f'import sys; assert sys.prefix == "/source/.venv"; raise SystemExit({code})'],
                               cwd=SOURCE, env=_nested_daemon_env(), timeout=15, capture_output=True)
        assert probe.returncode == code
    prefix = held_delivery(record, private_denials(tmp_path), monkeypatch)
    assert not runtimes.load().registered and not paths.token_file().exists()
    try:
        observations = []
        seals = asyncio.run(history_source(observations))
    finally:
        work.capacity()
    assert witness_file().read_bytes() == prefix
    provision()
    register()
    bodies = [secrets.token_hex(12) + ' @' + label for label in (NEW, A)]
    (ROOT / 'expected.json').write_text(json.dumps(dict(seq=1, body=bodies[0])))
    with daemon(record) as api:
        url = BASE + f'/agents/{A}/addressable-name'
        for rev, label in enumerate(('Sam', NEW), 1):
            row = api.put(url, json=dict(addressable_name=label, expected_name_revision=rev)).raise_for_status().json()
            assert (row['canonical_id'], row['addressable_name'], row['name_revision'], row['lifecycle']) == (
                A, label, rev + 1, 'active')
            resolve(api, label)
        before = names('alpha')
        for revision, label, reason in [(2, 'Again', 'stale_identity_revision'), (3, 'b', 'identity_name_unavailable')]:
            deny_without_effects(lambda: api.put(url, json=dict(addressable_name=label,
                                 expected_name_revision=revision)), 409, reason, 'code')
        def send(body: str) -> httpx.Response:
            return api.post(BASE + '/threads', json=dict(subject='v1 handoff', recipients=[NEW, 'b', 'c'], body_markdown=body))
        deny_without_effects(lambda: send('@Sam'),409,'former_name','code')
        for label, reason in [('missing_agent', 'unknown_identity'), ('manager', 'not_participant')]:
            deny_without_effects(lambda: send('@' + label),422,reason,'reason')
        assert names('alpha') == before
        assert witness_file().read_bytes() == prefix
        with closing(observe()) as db:
            assert not db.execute('SELECT 1 FROM threads').fetchall()
        thread = send(bodies[0]).raise_for_status().json()['thread_id']
        idle(api, 1)
        first, = coverage(thread, bodies[:1], False)
        full = witness(record, first, prefix=prefix)
        assert len(full.splitlines()) == 11 and len(full) <= 4632
    diagnostic_controls(tmp_path/'partial.db')
    queued = asyncio.run(enqueue(thread, bodies[1]))
    assert witness_file().read_bytes() == full
    attempts = coverage(thread, bodies, True)
    assert attempts[0] == first and attempts[1]['link'] == queued != first['link']
    record.update(attempts=attempts, names=[names(s) for s in ORGS], links=links())
    for slug in ORGS:
        with closing(observe(slug)) as db:
            assert db.execute('PRAGMA quick_check').fetchall() == [('ok',)]
        wal = Path(str(database(slug)) + '-wal')
        assert not wal.exists() or wal.stat().st_size == 0
    for fd in Path('/proc/self/fd').iterdir():
        try:
            target = Path(os.readlink(fd))
        except FileNotFoundError:
            continue
        assert not target.is_relative_to(LIVE)
    observations.append(witness_role(LIVE, 'delivery', 'queued-2-3'))
    with (ROOT/'observations.json').open('xb') as stream:
        stream.write(work.encoded(observations))
    LIVE.rename(SEALED)
    tree = inventory(SEALED)
    seals.append(['delivery', attest_role(SEALED,'delivery')])
    assert sum(len(row['orgs']) for _,row in seals) == 14
    HANDOFF.write_text(json.dumps(dict(tree=tree, seals=seals, parent=guard.manifest()['root'], bodies=bodies,
                                       thread=thread, queued=queued), sort_keys=True))
    record.update(seal=fingerprint(tree), handoff=digest(HANDOFF.read_bytes()))
    publish('source', record)


def test_v1_reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers.identity_rename import work
    role = work.enter('test_v1_reader', guard.manifest()['revision'])
    if role == 'S-diagnostic':
        returning_reader()
        return
    assert role == 'S-boot' and not (ROOT/'return.json').exists()
    record = isolated(tmp_path, monkeypatch)
    old = json.loads((ROOT / 'source.json').read_bytes())
    assert old['sha'] == record['sha'] and old['parent'] != record['parent']
    assert digest(HANDOFF.read_bytes()) == old['handoff']
    transfer = json.loads(HANDOFF.read_bytes())
    assert digest(transfer['parent'].encode()) == old['parent']
    assert not Path(transfer['parent']).exists()
    seals = transfer['seals']
    assert [role for role, _ in seals] == list(ROLES)
    for role, row in seals:
        assert set(row['orgs']) == set(role_slugs(role))
        assert fingerprint(inventory(role_path(role))) == row['tree']
    tree = transfer['tree']
    assert inventory(SEALED) == tree and fingerprint(tree) == old['seal']
    duplicate(SEALED, LIVE, tree)
    assert attest_role(LIVE, 'delivery') == seals[-1][1]
    assert inventory(LIVE) == tree and links() == old['links']
    assert [names(s) for s in ORGS] == old['names']
    thread, bodies = transfer['thread'], transfer['bodies']
    assert coverage(thread, bodies, True) == old['attempts']
    register()
    (ROOT / 'expected.json').write_text(json.dumps(dict(seq=3, body=bodies[1], first=bodies[0], thread=thread, queued=transfer['queued'])))
    first_read = None
    for count in (1, 0):
        with daemon(record) as api:
            resolve(api, NEW)
            idle(api, count)
            attempts = coverage(thread, bodies, False)
            assert attempts[0] == old['attempts'][0] and attempts[1]['link'] == transfer['queued']
            observed = witness(record, attempts[1])
            if first_read is None:
                first_read = (observed, attempts)
            else:
                assert first_read == (observed, attempts)
            assert [names(s) for s in ORGS] == old['names']
    assert inventory(SEALED) == tree and coverage(thread, bodies, False) == attempts
    assert [names(s) for s in ORGS] == old['names']
    witness(record, attempts[1])
    record.update(attempts=attempts, names=old['names'], seal=fingerprint(tree), links=links(), handoff=old['handoff'])
    try:
        asyncio.run(read_history(seals))
    finally:
        work.capacity()
    publish('reader', record)
