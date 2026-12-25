"""Private v1 fixture observations. Never export SQL, payloads or raw guard files."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

from runtime.identities.schema import preflight, read_rows, validate_names
from runtime.orchestrator._paths import OrgPaths

ROOT = Path('/scratch/naming-tests')
LIVE = ROOT / 'working'
SEALED = ROOT / 'sealed'
A = 'wellness_consultant'
NEW = 'Cedar'
DDL = '9b195182d835f50d527b52afe362312ee6c56f533d18c72a5de435394b98d75e'


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def fingerprint(value: object) -> str:
    return digest(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())


def inventory(root: Path) -> dict:
    """Walk physical entries, including SQLite sidecars and the canonical store."""
    result = {}
    assert root.resolve(strict=True) == root
    for path in [root, *sorted(root.rglob('*'))]:
        info = path.lstat()
        assert info.st_uid == os.getuid()
        data = None
        if stat.S_ISLNK(info.st_mode):
            data = os.readlink(path)
            assert not os.path.isabs(data) and path.resolve(strict=True).is_relative_to(root)
        elif stat.S_ISREG(info.st_mode):
            assert info.st_nlink == 1 and info.st_size <= 8 * 1024**2
            data = digest(path.read_bytes())
        else:
            assert stat.S_ISDIR(info.st_mode)
        result[str(path.relative_to(root))] = [info.st_mode, None if path.is_dir() else info.st_size, data]
    return result


def database(slug: str = 'alpha') -> Path:
    return OrgPaths(LIVE / 'runtime/orgs' / slug).db_path


def observe(slug: str = 'alpha') -> sqlite3.Connection:
    db = sqlite3.connect(database(slug).as_uri() + '?mode=ro', uri=True, timeout=2)
    db.execute('BEGIN')
    return db


def names(slug: str) -> str:
    assert preflight(database(slug), org_slug=slug) is None
    with closing(observe(slug)) as db:
        assert validate_names(db, org_slug=slug) == 1
        assert db.execute('SELECT * FROM identity_name_schema').fetchall() == [(1, 1, slug)]
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        owners, claims = read_rows(db)
        assert ('founder', 'founder', 'founder', 'founder', 1) in owners
        audits = db.execute(
            "SELECT task_id,agent,payload FROM audit_log WHERE action='identity_name_changed' ORDER BY id").fetchall()
        assert all(scope == actor == 'founder' for scope, actor, _ in audits)
        changes = [json.loads(payload) for _, _, payload in audits]
        if slug == 'alpha':
            assert ('agent', A, 'active', NEW, 3) in owners
            for key in (A, 'sam', NEW.lower()):
                assert (key, 'agent', A, int(key == A), 1) in claims
            assert changes == [dict(org_slug=slug, kind='agent', canonical_id=A, source='founder',
                                    actor='founder', old_label=old, new_label=new,
                                    old_revision=i, new_revision=i + 1)
                               for i, old, new in [(1, A, 'Sam'), (2, 'Sam', NEW)]]
        else:
            assert ('agent', A, 'active', A, 1) in owners and not changes
            assert db.execute('SELECT count(*) FROM thread_invocations').fetchone() == (0,)
        return fingerprint([owners, claims, changes])


def process(pid: int) -> list[int]:
    return [pid, int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19])]


def supervisor() -> None:
    """Own the orphaned nohup child for one wrapper start through its actual wait."""
    import ctypes
    import selectors

    libc = ctypes.CDLL(None, use_errno=True)
    assert libc.prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER
    flag = ctypes.c_int()
    assert libc.prctl(37, ctypes.byref(flag), 0, 0, 0) == 0 and flag.value == 1
    script = '/source/scripts/daemon.sh'
    home = Path(os.environ['HAPPYRANCH_DAEMON_HOME'])
    from guard import manifest, require_parent_environment
    require_parent_environment()
    assert Path.cwd() == Path('/source') and home == Path(manifest()['root']) / 'private'
    log = home / 'daemon.log'
    prior = log.read_bytes() if log.exists() else b''
    started = subprocess.run([script, 'start'], stdin=subprocess.DEVNULL, capture_output=True, timeout=135, check=True)
    wrapper, port = map(int, re.search(rb'daemon started \(pid (\d+), port (\d+)\)', started.stdout).groups())
    identity = process(wrapper)
    assert int(Path(f'/proc/{wrapper}/stat').read_text().rsplit(')', 1)[1].split()[1]) == os.getpid()
    assert os.waitpid(wrapper, os.WNOHANG) == (0, 0)
    print(json.dumps([identity, port]), flush=True)
    with selectors.DefaultSelector() as poll:
        poll.register(sys.stdin, selectors.EVENT_READ)
        requested = bool(poll.select(780)) and sys.stdin.readline() == 'stop\n'
    assert process(wrapper) == identity
    with subprocess.Popen([script, 'stop'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as stop:
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            pid, status = os.waitpid(wrapper, os.WNOHANG)
            if pid:
                break
            time.sleep(.05)
        output, _ = stop.communicate(timeout=max(.01, deadline - time.monotonic()))
        assert pid == wrapper and os.waitstatus_to_exitcode(status) == 0
        assert stop.returncode == 0 and output.strip() == b'daemon stopped'
    assert requested and not Path(f'/proc/{wrapper}').exists()
    assert not Path(f'/proc/self/task/{os.getpid()}/children').read_text().strip()
    raw = log.read_bytes()
    assert raw.startswith(prior) and len(raw) <= 8 << 20
    segment = raw[len(prior):]
    marker = b'workflow_integrity_monitor_closed cleared=True'
    assert segment.count(marker) == 1 and b'Application shutdown complete.' in segment.split(marker)[1]
    assert not any(m in segment for m in (b'Native runner shutdown failed', b'shutdown incomplete',
                                          b'Application shutdown failed', b'crashed'))
    print(digest(segment), flush=True)


PLAN = """#!/bin/bash
set -eu
set -C
status=0
python /source/tests/helpers/identity_rename/delivery.py "$@" || status=$?
printf '%d %d %d\\n' "$$" "$PPID" "$status" > "/scratch/naming-tests/shell-$$"
exit "$status"
"""


def callback() -> None:
    """One real, sequence-bound callback from inside the registered Claude stub."""
    from guard import manifest, validate_callback, validate_plan, witness

    thread, token, agent, slug, purpose = sys.argv[1:]
    assert (agent, slug, purpose) == (A, 'alpha', 'reply')
    prompt = sys.stdin.read(131073)
    assert len(prompt.encode()) <= 131072
    plan = json.loads((ROOT / 'expected.json').read_bytes())
    with closing(observe()) as db:
        row = db.execute("""SELECT running_from_seq, running_through_seq, acknowledged_through_seq
            FROM thread_reply_delivery_state WHERE running_invocation_token=? AND thread_id=?
            AND agent_name=?""", (token, thread, A)).fetchone()
        start, end, ack = row
        assert (start, end) == (ack + 1, plan['seq'])
        assert (start, end, ack) in ((1, 1, 0), (2, 3, 1))
        body, = db.execute('SELECT body_markdown FROM thread_messages WHERE thread_id=? AND seq=?',
                           (thread, end)).fetchone()
        assert body == plan['body'] and prompt.count(body) == 1
        assert 'Full message history follows.' in prompt
        assert f'Your invocation_token for this turn is: {token}\n' in prompt
        if end == 3:
            assert prompt.index(plan['first']) < prompt.index('@founder accepted 1') < prompt.index(body)
        exchange(db, thread, end, live=True)
        assert f'participating in thread {thread}:' in prompt
        assert f'Message {start} was posted to this thread' in prompt
        assert f'{start} through {end} (inclusive)' in prompt and token in prompt
        link = digest(token.encode())
        if 'queued' in plan:
            assert (thread, link) == (plan['thread'], plan['queued'])
    (ROOT / f'once-{end}').touch(exist_ok=False)
    binding = manifest()
    validate_callback(binding)
    payload = dict(thread_id=thread, speaker=A, invocation_token=token,
                   body_markdown=f'@founder accepted {end}', in_response_to_seq=end)
    script = os.environ['FAKE_CLAUDE_THREAD_PLAN']
    validate_plan(script)
    assert Path(script).read_bytes() == PLAN.encode()
    shell = process(os.getppid())
    parent = Path(f'/proc/{shell[0]}/stat').read_text().rsplit(')', 1)[1].split()[1]
    stub = process(int(parent))
    assert binding['stubs']['claude']['path'].encode() in Path(
        f'/proc/{stub[0]}/cmdline').read_bytes().split(b'\0')
    with (ROOT / f'child-{shell[0]}').open('x') as receipt:
        json.dump([shell, process(os.getpid()), stub], receipt)
    with tempfile.NamedTemporaryFile(mode='w') as request:
        json.dump(payload, request)
        request.flush()
        with subprocess.Popen([binding['callback'], 'threads', 'reply', '--org', slug,
                               '--thread-id', thread, '--from-file', request.name],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
            identity = process(child.pid)
            try:
                output, _ = child.communicate(timeout=30)
                status = child.returncode
                assert output == f'ok: reply seq={end+1} on {thread}\n'.encode()
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
    witness(dict(kind='delivery', stub=stub, plan=shell, callback=identity,
                 thread=thread, link=link, start=start, end=end, ack=ack, exit=status,
                 body=digest(body.encode()), agent=agent, org=slug))
    assert status == 0


def exchange(db: sqlite3.Connection, thread: str, frontier: int, *, live: bool) -> None:
    item, = db.execute("""SELECT thread_id,exchange_id,state,open_seq,close_seq,opened_at,last_activity_at
                          FROM thread_reply_exchange""")
    assert item[:5] == (thread, 1, 'open', 1, frontier)
    running, token, required = db.execute('''SELECT running_through_seq,queued_invocation_token,
        required_through_seq FROM thread_reply_delivery_state WHERE thread_id=? AND agent_name=?''',
                                          (thread, A)).fetchone()
    assert ((running is not None and running >= 1) or (token is not None and required >= 1)) is live
    opened, latest = map(datetime.fromisoformat, item[5:])
    now = datetime.now(timezone.utc)
    stamps = [datetime.fromisoformat(t) for t, in db.execute(
        'SELECT created_at FROM thread_messages WHERE thread_id=? ORDER BY seq', (thread,))]
    assert len(stamps) == frontier
    assert 0 <= (now - opened).total_seconds() < 4 * 3600 and opened <= latest <= now
    assert 0 <= (now - latest).total_seconds() < 300
    assert all(0 <= (right-left).total_seconds() < 300 for left, right in zip(stamps, stamps[1:]))
    assert db.execute("""SELECT exchange_id,agent_name,state FROM thread_exchange_deferrals
                         WHERE thread_id=? ORDER BY agent_name""", (thread,)).fetchall() == [
        (1, 'b', 'held'), (1, 'c', 'held')]


def coverage(thread: str, bodies: list[str], queued: bool) -> list[dict]:
    """Reconcile the durable owner, exact ordered wake events and physical attempt."""
    from runtime.infrastructure.thread_admission import ThreadLifecycle

    assert len(bodies) == 1 or (len(bodies) == 2 and bodies[0][:24] != bodies[1][:24])
    assert not queued or len(bodies) == 2
    with closing(observe()) as db:
        attempts = db.execute("""SELECT thread_id,agent_name,invocation_token,triggering_seq,
            status,started_at,consumed_at,reply_message_seq,purpose,id,session_id,executor
            FROM thread_invocations ORDER BY id""").fetchall()
        assert len(attempts) == len(bodies) == len({a[2][:8] for a in attempts})
        messages = db.execute("""SELECT seq,speaker,body_markdown,mentions_json,addresses_founder
            FROM thread_messages WHERE thread_id=? AND kind='message' ORDER BY seq""", (thread,)).fetchall()
        assert db.execute('SELECT count(*) FROM thread_messages').fetchone() == (len(messages),)
        assert len(messages) == 2 * len(bodies) - int(queued)
        exchange(db, thread, len(messages), live=queued)
        events = db.execute("""SELECT id,task_id,agent,action,payload FROM audit_log
                               WHERE action GLOB 'thread_reply_wake_*' ORDER BY id""").fetchall()
        history = {}
        for scope, actor, payload in db.execute(
                "SELECT task_id,agent,payload FROM audit_log WHERE action='thread_move_lifecycle' ORDER BY id"):
            state = ThreadLifecycle.model_validate_json(payload, strict=True)
            assert scope == state.thread_id == thread and actor == state.agent_id == A and state.org_slug == 'alpha'
            history.setdefault(state.invocation_id, []).append(state)
        result = []
        owners = []
        for index, (attempt, body) in enumerate(zip(attempts, bodies, strict=True)):
            tid, agent, token, trigger, status, started, consumed, reply, purpose, iid, sid, executor = attempt
            start, end = ((1, 1), (2, 3))[index]
            assert (tid, agent, trigger, purpose) == (thread, A, start, 'reply')
            assert re.fullmatch('[0-9a-f]{24} @' + (NEW if index == 0 else A), body)
            assert messages[end-1][:3] == (end, 'founder', body)
            assert json.loads(messages[end-1][3]) == [A] and messages[end-1][4] == 0
            pending = queued and index == 1
            lifecycle = history.pop(iid, [])
            actions = ['created']
            if not pending:
                if index:
                    actions.append('recovered')
                actions.extend(['claimed', 'settled'])
            for action in actions:
                _, scope, actor, verb, payload = events.pop(0)
                assert (scope, actor, verb) == (thread, A, 'thread_reply_wake_' + action)
                event = json.loads(payload)
                if action != 'settled':
                    expected = dict(agent_name=A, from_seq=start, through_seq=end, token_prefix=token[:8])
                    if action == 'recovered':
                        expected['kind'] = 'retained_queued'
                    assert fingerprint(event) == fingerprint(expected)
                else:
                    assert event['outcome'] == 'reply' and event['agent_name'] == A and event['claimed_at'] == started
                    assert (event['covered_from_seq'], event['covered_through_seq'],
                            event['acknowledged_through_seq'], event['required_through_seq']) == (start, end, end, end)
                    assert event['follow_on_token_prefix'] is event['decline_reason'] is None
                    assert event['catchup_minted'] is event['retry_required'] is False
            if pending:
                assert (status, started, consumed, reply, sid, executor) == ('pending', None, None, None, None, None)
                assert not lifecycle
            else:
                assert started and consumed and status == 'consumed' and reply == end + 1
                assert messages[end][:3] == (reply, A, f'@founder accepted {end}')
                assert json.loads(messages[end][3]) == [] and messages[end][4] == 1
                last = lifecycle[-1]
                assert all(s.session_id == sid and s.preparation_id == last.preparation_id for s in lifecycle)
                assert last.producer_settled and not last.unknown and not last.deferred
                launch, = last.attempts
                assert launch.executor == executor == 'claude' and launch.phase == 'initial'
                assert launch.ordinal == 0 and launch.possible_launch and launch.launched
                assert launch.settled and launch.quiescent
                owners.append((sid, last.preparation_id, launch.attempt_id))
            result.append(dict(thread=tid, start=start, end=end, link=digest(token.encode()),
                               status=status, reply=reply, body=digest(body.encode())))
        assert not events and not history
        assert all(len(set(column)) == len(owners) for column in zip(*owners))
        assert db.execute("""SELECT agent_name,agent_session_id FROM thread_participants
                             WHERE thread_id=? ORDER BY agent_name""", (thread,)).fetchall() == [
            ('b', None), ('c', None), (A, None)]
        states = db.execute("""SELECT agent_name,acknowledged_through_seq,required_through_seq,
            queued_invocation_token,running_invocation_token,running_from_seq,running_through_seq
            FROM thread_reply_delivery_state WHERE thread_id=? ORDER BY agent_name""", (thread,)).fetchall()
        assert states == [('b', 0, len(messages), None, None, None, None),
                          ('c', 0, len(messages), None, None, None, None),
                          (A, 1 if queued else end, end, token if queued else None, None, None, None)]
        return result


if __name__ == '__main__':
    if sys.argv[1:] == ['supervise']:
        supervisor()
    else:
        callback()
