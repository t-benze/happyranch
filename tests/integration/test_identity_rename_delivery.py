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
    A, DDL, LIVE, NEW, PLAN, ROOT, SEALED, coverage, database, digest, fingerprint, inventory,
    names, observe, process,
)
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


def provision() -> None:
    runtime = RuntimeDir.init(RUNTIME)
    settings = Settings(project_root=SOURCE)
    for slug in ORGS:
        org = runtime.orgs_dir / slug
        (org / 'org/agents').mkdir(parents=True)
        teams = TeamsRegistry({}, root=org)
        teams.add_team('engineering', 'manager')
        for worker in ROSTER[1:]:
            teams.add_worker('engineering', worker)
        for agent in ROSTER:
            ws = seed_workspace(org, agent)
            specs = materialize_workspace_skills(
                ws, settings, slug=slug, context='bootstrap', provider='claude', agent_name=agent,
                team='engineering', skills_root=SOURCE / 'runtime/skills', org_root=org)
            assert specs
            validate_workspace_skills_integrity(ws, specs, settings=settings, agent_name=agent)
        with closing(initialize_fresh_org_database(database(slug), expected_org_slug=slug)) as db:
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


def register() -> None:
    runtimes.register(RUNTIME)
    state = runtimes.load()
    assert state.active == RUNTIME and state.registered == [RUNTIME]


@contextmanager
def daemon(record: dict) -> Iterator[httpx.Client]:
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
            assert receipts['by_invocation_kind'] == ({'thread': 1} if count else {})
            assert receipts['by_terminal_reason'] == ({'success': 1} if count else {})
            assert receipts['quiescent_count'] == count and not health['residue']['admission_blocked']
            consecutive += 1
            if consecutive == 6:
                return
        else:
            consecutive = 0
        time.sleep(.4)
    pytest.fail('supervisor did not drain')


def witness(record: dict, expected: dict) -> None:
    raw = witness_file().read_bytes()
    assert len(raw) <= 65536 and all(len(line) < 1024 for line in raw.splitlines())
    stub, callback, delivery = map(json.loads, raw.splitlines())
    assert stub['kind'] == 'stub' and stub['provider'] == 'claude'
    assert stub['source_sha'] == callback['source_sha'] == record['sha']
    assert stub['stub_sha256'] == record['stubs']['claude']
    assert stub['plan_sha256'] == digest(Path(os.environ['FAKE_CLAUDE_THREAD_PLAN']).read_bytes())
    assert callback['kind'] == 'callback' and callback['cli_sha256'] == record['cli']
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


def test_v1_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record = isolated(tmp_path, monkeypatch)
    assert not LIVE.exists() and not SEALED.exists()
    for code in (0, 19):
        probe = subprocess.run(['uv', 'run', 'python', '-c',
                                f'import sys; assert sys.prefix == "/source/.venv"; raise SystemExit({code})'],
                               cwd=SOURCE, env=_nested_daemon_env(), timeout=15, capture_output=True)
        assert probe.returncode == code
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
            denied = api.put(url, json=dict(addressable_name=label, expected_name_revision=revision))
            assert denied.status_code == 409 and denied.json()['detail']['code'] == reason
        def send(body: str) -> httpx.Response:
            return api.post(BASE + '/threads', json=dict(subject='v1 handoff', recipients=[NEW, 'b', 'c'], body_markdown=body))
        refused = send('@Sam')
        assert refused.status_code == 409 and refused.json()['detail']['code'] == 'former_name'
        for label, reason in [('missing_agent', 'unknown_identity'), ('manager', 'not_participant')]:
            denied = send('@' + label)
            assert denied.status_code == 422 and denied.json()['detail']['reason'] == reason
        assert names('alpha') == before
        assert not witness_file().exists()
        with closing(observe()) as db:
            assert not db.execute('SELECT 1 FROM threads').fetchall()
        thread = send(bodies[0]).raise_for_status().json()['thread_id']
        idle(api, 1)
        first, = coverage(thread, bodies[:1], False)
        witness(record, first)
    queued = asyncio.run(enqueue(thread, bodies[1]))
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
    LIVE.rename(SEALED)
    tree = inventory(SEALED)
    HANDOFF.write_text(json.dumps(dict(tree=tree, parent=guard.manifest()['root'], bodies=bodies,
                                       thread=thread, queued=queued), sort_keys=True))
    record.update(seal=fingerprint(tree), handoff=digest(HANDOFF.read_bytes()))
    publish('source', record)


def test_v1_reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record = isolated(tmp_path, monkeypatch)
    old = json.loads((ROOT / 'source.json').read_bytes())
    assert old['sha'] == record['sha'] and old['parent'] != record['parent']
    assert digest(HANDOFF.read_bytes()) == old['handoff']
    transfer = json.loads(HANDOFF.read_bytes())
    assert digest(transfer['parent'].encode()) == old['parent']
    assert not Path(transfer['parent']).exists()
    tree = transfer['tree']
    assert inventory(SEALED) == tree and fingerprint(tree) == old['seal']
    shutil.copytree(SEALED, LIVE, symlinks=True)
    assert inventory(LIVE) == tree and links() == old['links']
    assert [names(s) for s in ORGS] == old['names']
    thread, bodies = transfer['thread'], transfer['bodies']
    assert coverage(thread, bodies, True) == old['attempts']
    register()
    (ROOT / 'expected.json').write_text(json.dumps(dict(seq=3, body=bodies[1], first=bodies[0], thread=thread, queued=transfer['queued'])))
    for count in (1, 0):
        with daemon(record) as api:
            resolve(api, NEW)
            idle(api, count)
            attempts = coverage(thread, bodies, False)
            assert attempts[0] == old['attempts'][0] and attempts[1]['link'] == transfer['queued']
            witness(record, attempts[1])
            assert [names(s) for s in ORGS] == old['names']
    assert inventory(SEALED) == tree and coverage(thread, bodies, False) == attempts
    assert [names(s) for s in ORGS] == old['names']
    witness(record, attempts[1])
    record.update(attempts=attempts, names=old['names'], seal=fingerprint(tree), links=links(), handoff=old['handoff'])
    publish('reader', record)
