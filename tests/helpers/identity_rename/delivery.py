"""Private v1 fixture observations. Never export SQL, payloads or raw guard files."""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile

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
        changes = [json.loads(row[0]) for row in db.execute(
            "SELECT payload FROM audit_log WHERE action='identity_name_changed' ORDER BY id")]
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


def callback() -> None:
    """One real, sequence-bound callback from inside the registered Claude stub."""
    from guard import manifest, validate_callback, witness

    thread, token, agent, slug, purpose = sys.argv[1:]
    assert (agent, slug, purpose) == (A, 'alpha', 'reply')
    prompt = sys.stdin.read(131073)
    assert len(prompt) <= 131072
    plan = json.loads((ROOT / 'expected.json').read_bytes())
    with closing(observe()) as db:
        row = db.execute("""SELECT running_from_seq, running_through_seq, acknowledged_through_seq
            FROM thread_reply_delivery_state WHERE running_invocation_token=? AND thread_id=?
            AND agent_name=?""", (token, thread, A)).fetchone()
        start, end, ack = row
        assert (start, end) == (ack + 1, plan['seq'])
        body, = db.execute('SELECT body_markdown FROM thread_messages WHERE thread_id=? AND seq=?',
                           (thread, end)).fetchone()
        assert body == plan['body'] and body in prompt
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
    stub = process(os.getppid())
    with tempfile.NamedTemporaryFile(mode='w') as request:
        json.dump(payload, request)
        request.flush()
        with subprocess.Popen([binding['callback'], 'threads', 'reply', '--org', slug,
                               '--thread-id', thread, '--from-file', request.name],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
            identity = process(child.pid)
            try:
                status = child.wait(timeout=30)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
    witness(dict(kind='delivery', stub=stub, plan=process(os.getpid()), callback=identity,
                 thread=thread, link=link, start=start, end=end, ack=ack, exit=status,
                 body=digest(body.encode()), agent=agent, org=slug))
    assert status == 0


def coverage(thread: str, bodies: list[str], queued: bool) -> list[dict]:
    """Reconstruct every attempt from the durable owner, correlated with its audits."""
    with closing(observe()) as db:
        attempts = db.execute("""SELECT thread_id,agent_name,invocation_token,triggering_seq,
            status,started_at,consumed_at,reply_message_seq,purpose FROM thread_invocations ORDER BY id""").fetchall()
        assert len(attempts) == len(bodies)
        messages = db.execute("""SELECT seq,speaker,body_markdown,mentions_json,addresses_founder
            FROM thread_messages WHERE thread_id=? ORDER BY seq""", (thread,)).fetchall()
        assert len(messages) == 2 * len(bodies) - int(queued)
        audits = [json.loads(payload) | {'action': action} for action, payload in db.execute(
            """SELECT action,payload FROM audit_log WHERE task_id=? AND action IN
            ('thread_reply_wake_created','thread_reply_wake_claimed','thread_reply_wake_settled')
            ORDER BY id""", (thread,))]
        assert len(audits) == 3 * len(bodies) - 2 * int(queued)
        result = []
        for index, (attempt, body) in enumerate(zip(attempts, bodies, strict=True)):
            tid, agent, token, trigger, status, started, consumed, reply, purpose = attempt
            start, end = 2 * index, 2 * index + 1
            assert (tid, agent, trigger, purpose) == (thread, A, start or 1, 'reply')
            assert messages[start][:3] == (end, 'founder', body)
            assert json.loads(messages[start][3]) == [A] and messages[start][4] == 0
            pending = queued and index == len(bodies) - 1
            for offset, action in enumerate(['created'] if pending else ['created', 'claimed']):
                event = audits[3 * index + offset]
                assert event['action'] == 'thread_reply_wake_' + action
                assert event['token_prefix'] == token[:8] and event['agent_name'] == A
                assert (event['from_seq'], event['through_seq']) == (trigger, end)
            if pending:
                assert (status, started, consumed, reply) == ('pending', None, None, None)
            else:
                event = audits[3 * index + 2]
                assert event['action'] == 'thread_reply_wake_settled' and event['outcome'] == 'reply'
                assert event['agent_name'] == A and event['claimed_at'] == started
                assert (event['covered_from_seq'], event['covered_through_seq'],
                        event['acknowledged_through_seq'], event['required_through_seq']) == (trigger, end, end, end)
                assert started and consumed and status == 'consumed' and reply == end + 1
                assert messages[end][:3] == (reply, A, f'@founder accepted {end}')
                assert messages[end][4] == 1
            result.append(dict(thread=tid, start=trigger, end=end, link=digest(token.encode()),
                               status=status, reply=reply, body=digest(body.encode())))
        assert db.execute('SELECT agent_name FROM thread_participants WHERE thread_id=? ORDER BY agent_name',
                          (thread,)).fetchall() == [('b',), ('c',), (A,)]
        assert db.execute('SELECT state,open_seq FROM thread_reply_exchange WHERE thread_id=?',
                          (thread,)).fetchall() == [('open', 1)]
        assert db.execute('SELECT agent_name FROM thread_exchange_deferrals WHERE thread_id=? ORDER BY agent_name',
                          (thread,)).fetchall() == [('b',), ('c',)]
        states = db.execute("""SELECT agent_name,acknowledged_through_seq,required_through_seq,
            queued_invocation_token,running_invocation_token FROM thread_reply_delivery_state
            WHERE thread_id=? ORDER BY agent_name""", (thread,)).fetchall()
        assert states == [('b', 0, len(messages), None, None), ('c', 0, len(messages), None, None),
                          (A, 1 if queued else end, end, token if queued else None, None)]
        return result


if __name__ == '__main__':
    callback()
