"""Fixed offline workload and closed receipt schema. No pytest imports here."""
from __future__ import annotations

import base64
from contextlib import closing
from decimal import Decimal
from hashlib import sha1, sha256
import json
import lzma
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import subprocess
import sys
import time
from xml.etree import ElementTree as ET

ROOT = Path('/scratch/naming-tests')
OUT = Path('/evidence')
NODES = ('test_v1_source', 'test_v1_reader')
MODULE = 'tests/integration/test_identity_rename_delivery.py'
CLASS = MODULE[:-3].replace('/', '.')
PINS = {
    'runtime': '85f44c8c03afde86a2bddef4563b7bfafa1f36e2',
    'cli': 'e695221f1ecc2f5fc31b7fc1ede6803c58e5ad35',
    'web': '309f4e676a30c80a5dbab68f661d1d5e97757aff',
    'runtime/skills/bundled': '5fdea1a7a9f2e52f3c3e5d789c2bbe050bdfa724',
    'tests/helpers/integration_parent.py': 'afe8622e6f8c9b7c286fcab31584556decabf6ad',
    'tests/helpers/integration_stub_guard': '8c55b3d6549c8f1e39c52e13b8d206a54db2c7f7',
    'tests/helpers/identity_names/naming-v1.sql': '08caceebc3f7f26d1be70af19023a94923cb9c78',
    'scripts/fixtures/naming_structural_admission/naming-v1.sql': '08caceebc3f7f26d1be70af19023a94923cb9c78',
}


BASE = '42c3d7e59c5ee6d3388b5979d632253a4112de44'
BASE_TREE = 'e480bb6c6b43e7a0a18d4df1d9494296f88fa664'
PENDING = Path('tests/helpers/identity_rename/legacy-pending-v1.json.xz')
SUPPORT = {MODULE, 'docs/operations/local-ci.md',
           *(f'tests/helpers/identity_rename/{name}.py' for name in ('controls', 'work', 'delivery', 'hosted'))}
# Recursive M manifest excluding only the six reviewed text owners. Includes both job exclusions.
UNCHANGED = '13f91468a72b56ecbc8f810774628a021fa91b585266c2a1e9e0b274b8bcece2'


def git(*args: str) -> str:
    return subprocess.check_output(['git', *args], text=True, timeout=10).strip()


def compare_source(expected: str, head: str, tree: str, status: str, pins: dict) -> None:
    if not re.fullmatch('[a-f0-9]{40}', expected) or head != expected:
        raise ValueError('head')
    if not re.fullmatch('[a-f0-9]{40}', tree) or (head == BASE and tree != BASE_TREE):
        raise ValueError('tree')
    if status:
        raise ValueError('dirty')
    if pins.keys() != PINS.keys():
        raise ValueError('pin set')
    for path, value in PINS.items():
        if pins[path] != value:
            raise ValueError(path)


def manifest(sha: str) -> dict:
    raw = subprocess.check_output(['git', 'ls-tree', '-r', '-z', sha], timeout=10)
    result = {}
    for line in raw.removesuffix(b'\0').split(b'\0'):
        entry, path = line.split(b'\t', 1)
        assert path not in result
        result[path] = entry
    return result


def delta(entries: dict, support: bool) -> None:
    other = dict(entries)
    for name in SUPPORT:
        if not re.fullmatch(rb'100644 blob [a-f0-9]{40}', other.pop(name.encode(), b'')):
            raise ValueError('support path or mode')
    if support and other.pop(bytes(PENDING), None) != b'100644 blob 7440f775b81c6fe0ed9e087ac7e11331bf951e65':
        raise ValueError('pending asset')
    if digest(b''.join(entry + b'\t' + path + b'\0' for path, entry in other.items())) != UNCHANGED:
        raise ValueError('outside support')


def tracked(entries: dict) -> None:
    for name, entry in entries.items():
        mode, kind, oid = entry.split()
        path = Path(os.fsdecode(name))
        assert kind == b'blob' and path.parent.resolve(strict=True) == Path.cwd() / path.parent
        info = path.lstat()
        if mode == b'120000':
            assert path == Path('CLAUDE.md') and path.is_symlink()
            raw = os.readlink(name)
        else:
            assert path.is_file() and not path.is_symlink() and mode == (b'100755' if info.st_mode & 0o111 else b'100644')
            raw = path.read_bytes()
        # Reproduce Git's raw object identity without text conversion or filters.
        assert sha1(b'blob %d\0' % len(raw) + raw).hexdigest().encode() == oid


def clean(sha: str) -> str:
    head = git('rev-parse', 'HEAD')
    tree = git('rev-parse', head + '^{tree}')
    observed = git('rev-parse', *(head + ':' + key for key in PINS)).splitlines()
    compare_source(sha, head, tree, git('status', '--porcelain', '--untracked-files=all'),
                   dict(zip(PINS, observed, strict=True)))
    entries = manifest(head)
    delta(entries, head != BASE)
    tracked(entries)
    if head != BASE:
        pending_files(read(PENDING))
    assert git('rev-parse', sha + '^{tree}') == tree
    return tree


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def read(path: Path, cap: int = 8 * 1024**2) -> bytes:
    def identity(info: os.stat_result) -> tuple:
        assert stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
        assert 0 < info.st_size <= cap
        return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    before = identity(path.lstat())
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        assert identity(os.fstat(stream.fileno())) == before
        data = stream.read(cap + 1)
        assert identity(os.fstat(stream.fileno())) == before == identity(path.lstat())
        assert len(data) == before[3]
        return data


def receipt(raw: bytes) -> dict:
    value = json.loads(raw.decode(), object_pairs_hook=unique, parse_constant=invalid_number)
    assert type(value) is dict and encoded(value) == raw and len(raw) <= 65536
    return value


CUTS = ('before', 'absent', 'returned')
PENDING_FILES = {
    'db': 'happyranch.db', 'marker': '.org_settings_seeded', 'mirror': 'org/.workflow-authority.json',
    'config': 'org/config.yaml', 'teams': 'org/teams.yaml', 'manager': 'org/agents/manager.md',
    **{name: f'org/agents/_pending/{name}.md' for name in ('plain', 'chosen', 'waiting')},
}


def unique(items: list) -> dict:
    if len(items) != len(dict(items)):
        raise ValueError('duplicate key')
    return dict(items)


def invalid_number(_: str) -> None:
    raise ValueError('non-integer number')


def strict(raw: bytes) -> dict:
    result = json.loads(raw.decode('utf-8'), object_pairs_hook=unique, parse_constant=invalid_number,
                        parse_float=invalid_number)
    assert type(result) is dict and json.dumps(
        result, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode() == raw
    return result


def unpack(raw: bytes, size: int, checksum: str, limit: int, memory: int) -> dict:
    stream = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=memory)
    decoded = stream.decompress(raw, max_length=limit + 1)
    assert stream.eof and not stream.unused_data and stream.check == lzma.CHECK_CRC64
    assert len(decoded) == size <= limit and digest(decoded) == checksum
    return strict(decoded)


def binary(text: str, size: int, checksum: str) -> bytes:
    assert type(text) is str and len(text) == 4 * ((size + 2) // 3)
    value = base64.b64decode(text, validate=True)
    assert len(value) == size and base64.b64encode(value).decode() == text and digest(value) == checksum
    return value


def pending_files(raw: bytes) -> dict:
    """Authenticate the whole historical input before interpreting a single filename."""
    assert len(raw) == 85200 <= 1 << 20
    assert digest(raw) == '0b8a7dd1bad83d030539517296e8fe26ea5d554fd09c93da12849763e11d8cf3'
    obj = unpack(raw, 12503388, '59e3f5adc05cc371c33ae1233b7ee3c214c52b8d36f9a0978b1c6bd53dac61be',
                 20 << 20, 32 << 20)
    cuts, blobs = obj.pop('cuts'), obj.pop('blobs')
    assert obj == dict(format='legacy-pending-v1', producer='7cf6863e73db1425fd64a20cf25c401a5eaed6fb',
                       lock_sha256='bc4d35cc877f360d55ee22e7438b59fd01ae3ad0339ddaac392d8efcebb9f2d3',
                       environment_sha256='028906c6b355d79fdc331ec10f545d178ae21aefc15409eb2a05b789f8c35a48',
                       generator_sha256='51c4d029e970863e26087f4efc90ed0338186fa88b6486e82b71fac3aac3878c')
    assert len(encoded(cuts)) == 54571
    assert digest(encoded(cuts)) == '32b5f288e95f7d44889b2fc39139becda9566bfd56ceb3a68ae82531f815c1b9'
    excluded = 'db-wal db-shm db-journal terminated workspaces credentials instructions skills registration'
    excluded += ' active-plain active-chosen active-waiting active-founder'
    operations = (['enroll-plain', 'enroll-chosen', 'enroll-waiting', 'chosen-Amber'],
                  ['reject-plain', 'reject-chosen'], ['return-plain', 'return-chosen'])
    result = {}
    used = set()
    previous = None
    for i, (name, cut) in enumerate(zip(CUTS, cuts, strict=True)):
        meta = cut['checkpoint']
        assert cut == dict(name=name, ordinal=i+1, org='alpha', previous=previous, checkpoint=meta,
                           checkpoint_sha256=digest(encoded(meta)), dir_mode=0o700,
                           directories=['org', 'agents', 'pending', 'threads'], operations=operations[i])
        previous = digest(encoded(cut))
        missing = ['chosen', 'plain'] if name == 'absent' else []
        assert meta['absent'] == missing + excluded.split()
        assert set(meta['files']) == PENDING_FILES.keys() - set(missing)
        assert len(meta['files']) + len(meta['absent']) + 4 <= 64
        files = {}
        for role, info in meta['files'].items():
            size, checksum = info['size'], info['sha256']
            assert info['mode'] == 0o600 and 0 <= size <= (4194304 if role == 'db' else 262144)
            data = binary(blobs[checksum], size, checksum)
            used.add(checksum)
            assert not data.startswith((b'#!', b'MZ', b'\x7fELF', b'PK\x03\x04'))
            assert not re.search(rb'/home/|/tmp/|/usr/|benze|TASK-23541|Bearer |-----BEGIN |ghp_|github_pat_|AKIA|hrreg_', data)
            if role == 'db':
                assert data.startswith(b'SQLite format 3\0')
                assert len(set(re.findall(rb'sess-[0-9a-f]{32}', data))) == 1
            else:
                assert b'\0' not in data and data.decode().encode() == data
            files[role] = data
        assert sum(len(v) for k, v in files.items() if k != 'db') <= 262144
        result[name] = meta, files
    assert len(used) == 16 and used == blobs.keys()
    return result


def frame(value: object, *, history: bool = False) -> bytes:
    """Keep the original writer's storage classes, rowids and byte lengths."""
    if value is None:
        tag, body = b'n', b''
    elif type(value) is int:
        tag, body = b'i', struct.pack('>q', value)
    elif type(value) is float:
        tag, body = b'r', struct.pack('>d', value)
    elif isinstance(value, str):
        tag, body = b't', value.encode()
    elif isinstance(value, bytes):
        tag, body = b'b', value
    else:
        assert isinstance(value, (list, tuple))
        tag, body = b'l', b''.join(frame(item, history=history) for item in value)
    if history:
        tag = b'F' if tag == b'r' else tag.upper()
    return tag + struct.pack('>Q', len(body)) + body


def tables(db: sqlite3.Connection) -> dict:
    def query(sql: str) -> list[tuple]:
        with closing(db.execute(sql)) as cursor:
            return [tuple(row) for row in cursor]
    assert query('PRAGMA integrity_check') == [('ok',)]
    assert not query('PRAGMA foreign_key_check')
    rows = {'#': query('SELECT rowid,* FROM sqlite_schema ORDER BY rowid')}
    for _, kind, name, _, _, sql in rows['#']:
        if kind != 'table':
            continue
        assert re.fullmatch('[A-Za-z_0-9]+', name)
        fields, order = 'rowid,*', 'rowid'
        if 'WITHOUT ROWID' in sql.upper():
            fields = '*'
            order = {'workflow_seq_pending':'initiator_task_id,notification_id',
                     'task_thread_links':'root_task_id'}[name]
        rows[name] = query(f'SELECT {fields} FROM "{name}" ORDER BY {order}')
    return rows


def immutable(path: Path) -> dict:
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True, timeout=0)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('BEGIN')
        return tables(db)


def restore_pending(root: Path, name: str, meta: dict, files: dict) -> dict:
    assert name in CUTS and root.parent.resolve(strict=True) == root.parent
    root.mkdir(mode=0o700)
    for directory in ('org', 'org/agents', 'org/agents/_pending', 'threads'):
        (root / directory).mkdir(mode=0o700)
    for role, raw in files.items():
        path = root / PENDING_FILES[role]
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as out:
            assert out.write(raw) == len(raw)
    rows = immutable(root / PENDING_FILES['db'])
    assert {str(p.relative_to(root)) for p in root.rglob('*') if not p.is_dir()} == {
        PENDING_FILES[k] for k in files}
    for role, raw in files.items():
        path = root / PENDING_FILES[role]
        info = path.lstat()
        assert info.st_mode == 0o100600 and info.st_nlink == 1 and path.read_bytes() == raw
    assert len(rows) == 172 and len(rows['#']) == 794 and digest(frame(rows['#'])) == meta['schema']
    assert {k: digest(frame(v)) for k, v in rows.items() if k != '#'} == meta['typed']
    assert sum(len(v) for k, v in rows.items() if k != '#') == meta['rows'] == (65, 72, 83)[CUTS.index(name)]
    assert frame(rows['identity_name_owners']) == frame(meta['owners'])
    assert frame(rows['identity_name_claims']) == frame(meta['claims'])
    assert rows['identity_name_schema'] == [(1, 1, 1, 'alpha')]
    assert rows['tasks'][0][:7] == (1, 'TASK-001', 'in_progress', 'manager', 'engineering', 'Synthetic setup only.', 'task')
    assert rows['workflow_task_ownership'] == [(1, 'TASK-001', 'alpha', 1, 'legacy', None)]
    assert not any(rows[k] for k in ('workflow_seq_pending', 'task_pause_controls', 'team_move_operations'))
    journal = rows['workflow_publication_journals']
    assert len(journal) == meta['generation'] == (5, 7, 9)[CUTS.index(name)]
    for i, row in enumerate(journal, 1):
        assert row[0] == i and row[2:5] == ('org/alpha', i, i-1)
        assert digest(row[5]) == row[6] and row[10] == 'cache_installed'
    assert journal[-1][5] == files['mirror']
    assert rows['workflow_authority_pointers'] == [(1, 'org/alpha', len(journal), journal[-1][1],
                                                    digest(files['mirror']), 'ready', 0)]
    assert strict(files['mirror'])['teams'][0]['workers'] == sorted(meta['roster'])
    return rows


# Independently reviewed old-writer observations. No generated substitute for an absent history.
WORKFLOW_INPUTS = {
    'complete': (3182592, 'a9954b83de924dc63c28c60e42ed76c610b99981e4fd8c9b8f92e4454a21829c',
                 117, '9e7507f000868bd0fd5eab76292bfa3aa48be9babbe2efacd750d5a602b0769a'),
    'cancelled': (3170304, '21ebd9375d26788026855512f9b8e58222980e8ca602d4b1c9c54e47020b4fc8',
                  112, 'aa10bc8ce96e192f453f8e697c0d3ffde15485eccb276d694bd956f62137b160'),
    'held': (3198976, '7e195dd0ceb3630b614d1e854b96547e907f09f6df0963378da966c8a1fb2120',
             137, '481bdbf9239c60c973abc4923e7ca78b9e93a5e141e806a263a5166cfb8ec313'),
    'queued': (3166208, '9756bdd91714f1decf15f0613850fe5850e5bd7075ab850950156369b3df2f39',
               97, '029821ed1a8998f737b23177bd55c61ecf652f1b5229b6174e11b030d6888f06'),
}


def workflow_inputs() -> dict:
    raw = read(Path('scripts/fixtures/workflow-pin-history.json.xz'))
    assert len(raw) == 136432 and digest(raw) == '417c3e5551ea4924d2e01d415fcb3a18f86ec8e6db64b97187ee9630b68d3bc9'
    obj = unpack(raw, 38369951, '67990855da4fd471f4cd33720e91cb8fe2097c37e7f92d78b0e9b7df66514fd8',
                 38369951, 64 << 20)
    assert set(obj) == {'writer', 'snapshots'} and obj['writer'] == '6ebe3d088c29066ecd23844009480717c66e036c'
    snapshots = obj['snapshots']
    assert set(snapshots) == set('source queued bound result held job cancelling complete cancelled'.split())
    for row in snapshots.values():
        assert set(row) == set('callback commands db digest receipts views'.split())
        assert len(row['commands']) == 2 and len(row['receipts']) == 4
        assert set(row['callback']) == set('agent confidence decision output_summary session_id status'.split())
        for document in [*row['receipts'].values(), *row['views'].values()]:
            json.loads(document, object_pairs_hook=unique, parse_constant=invalid_number)
    return {k: snapshots[k] for k in WORKFLOW_INPUTS}


def history_digest(rows: dict) -> str:
    return digest(frame(sorted((key, group) for key, group in rows.items() if key != '#'), history=True))


def restore_history(root: Path, name: str, snapshot: dict) -> dict:
    size, checksum, count, expected = WORKFLOW_INPUTS[name]
    assert snapshot['digest'] == checksum
    raw = binary(snapshot['db'], size, checksum)
    assert raw[18:20] == b'\x02\x02' and root.parent.resolve(strict=True) == root.parent
    root.mkdir(mode=0o700)
    path = root / 'happyranch.db'
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600), 'wb') as stream:
        assert stream.write(raw) == size
    assert read(path) == raw
    rows = immutable(path)
    assert len(rows) == 176 and len(rows['#']) == 817
    assert sum(len(group) for key, group in rows.items() if key != '#') == count
    assert history_digest(rows) == expected
    assert rows['identity_name_schema'] == [(1, 1, 1, 'scratch')]
    obsolete = ('workflow_seq_author_operations', 'workflow_seq_author_versions', 'workflow_seq_retirements')
    assert all(rows[key] == [] for key in obsolete)
    guards = ('workflow_seq_definitions_no_replace', 'workflow_seq_definitions_no_sentinel')
    group = sorted((n, sql) for _, _, n, table, _, sql in rows['#'] if table in obsolete or n in guards)
    assert len(group) == 22 and {n for n, _ in group} >= set(guards)
    assert digest(encoded(group)) == 'bd3d0a20cc96150829968bce8de7ac26f40bbf21169571772483d7a374f64f00'
    assert list(root.iterdir()) == [path] and read(path) == raw
    return rows


def hashes(*values: str) -> None:
    assert all(re.fullmatch('[a-f0-9]{64}', value) for value in values)


def positive(row: dict, index: int, sha: str) -> None:
    """Closed allowlist before copying anything out of the work namespace."""
    assert set(row) == set('sha python parent shim stubs cli denials boots delivery plan witness attempts names links seal handoff'.split())
    assert row['sha'] == sha and type(row['denials']) is int and row['denials'] == 6
    assert set(row['stubs']) == {'claude', 'codex', 'opencode'} and len(row['names']) == 2
    hashes(*(row[k] for k in 'python parent shim cli plan witness links seal handoff'.split()),
           *row['stubs'].values(), *row['names'])
    for key, path in [('cli', 'cli/main.py'), *[(k, f'tests/integration/fake_{k}.sh') for k in row['stubs']]]:
        assert digest(Path(path).read_bytes()) == (row['cli'] if key == 'cli' else row['stubs'][key])

    def pid(value: list) -> None:
        assert len(value) == 2 and all(type(n) is int and n > 0 for n in value)

    assert len(row['boots']) == index + 1
    for boot in row['boots']:
        assert set(boot) == {'daemon', 'wrapper', 'port', 'backend', 'closed'}
        assert boot['closed'] is True and type(boot['port']) is int and 0 < boot['port'] <= 65535
        assert boot['backend'] in ('macos-process-group', 'linux-systemd-cgroup-v2')
        pid(boot['wrapper'])
        pid(boot['daemon'])
    delivery = row['delivery']
    assert set(delivery) == set('kind stub plan callback thread link start end ack exit body agent org'.split())
    assert (delivery['kind'], delivery['agent'], delivery['org']) == ('delivery', 'wellness_consultant', 'alpha')
    assert all(type(delivery[k]) is int for k in ('exit','ack','start','end'))
    assert delivery['exit'] == 0 and delivery['ack'] == index
    for key in ('stub', 'plan', 'callback'):
        pid(delivery[key])
    first, second = row['attempts']
    assert first['link'] != second['link'] and first['body'] != second['body']
    for i, attempt in enumerate(row['attempts']):
        assert set(attempt) == set('thread start end link status reply body'.split())
        assert re.fullmatch(r'THR-[0-9]+', attempt['thread']) and attempt['thread'] == delivery['thread']
        hashes(attempt['link'], attempt['body'])
        assert type(attempt['start']) is type(attempt['end']) is int
        assert (attempt['start'], attempt['end']) == (1 + i, 1 + 2 * i)
        assert (attempt['status'], attempt['reply']) == (('consumed', 2 + 2*i) if i <= index else ('pending', None))
    assert all(delivery[k] == row['attempts'][index][k] for k in ('start', 'end', 'body', 'link'))


def verify(files: dict[str, bytes], sha: str, code: int, tree: str, *, window_ns: int = 780_000_000_000) -> dict:
    manifest = receipt(files['result.json'])
    assert set(manifest) == {'sha', 'tree', 'exit', 'stages', 'missing', 'closed'}
    assert type(code) is int and 0 <= code <= 255 and type(manifest['exit']) is int
    assert (manifest['sha'], manifest['tree'], manifest['exit']) == (sha, tree, code)
    assert manifest['closed'] is True
    expected = {'result.json', 'evidence-sentinel'}
    assert files['evidence-sentinel'] == sha.encode()
    stages = manifest['stages']
    assert type(stages) is list and len(stages) <= 2 and (code or len(stages) == 2)
    assert manifest['missing'] == list(NODES[len(stages):])
    failed = bool(stages and stages[-1]['exit'])
    total_ns = 0
    if code:
        expected.add('failure.json')
        assert 'failure.json' in files
        failure = receipt(files['failure.json'])
        attempt = failure['attempt']
        phase = 'xml' if failed else 'post' if len(stages) == 2 else 'before' if attempt is None else 'wait'
        if phase == 'wait':
            total_ns = failure['wait_ns']
            assert type(total_ns) is int and total_ns > 0
            assert set(attempt) == {'pid', 'start', 'exit'}
            assert all(type(v) is int and v > 0 for v in attempt.values())
            if stages:
                assert attempt['pid'] != stages[-1]['pid'] and attempt['start'] > stages[-1]['start']
        elif phase == 'xml':
            assert encoded(attempt) == encoded({k: stages[-1][k] for k in ('pid', 'start', 'exit')})
        else:
            assert attempt is None
        faults = failure['faults']
        assert type(faults) is list and faults == [key for key in
            ('wait_capacity','validation','final_capacity') if key in faults]
        # A wait can fail before XML or with a failed XML projection. All
        # other failures belong to the verifier, never to a prior good child.
        if attempt is None:
            assert code == 125 and faults, 'unwitnessed verifier exit'
            if phase == 'before':
                assert 'validation' in faults or 'wait_capacity' in faults, 'no stopping fault'
        else:
            assert attempt['exit'] == code, 'failed child exit'
        assert 'wait_capacity' not in faults or stages or attempt, 'capacity without wait'
        assert encoded(failure) == encoded(failure_record(stages, code, phase, attempt, faults,
                                                         wait_ns=total_ns or None))
    for i, stage in enumerate(stages):
        node = NODES[i]
        assert set(stage) == set('node ordinal exit log_bytes log_sha256 xml_sha256 xml_bytes error seconds python pid start'.split())
        assert stage['node'] == MODULE + '::' + node and stage['ordinal'] == i + 1
        assert all(type(stage[key]) is int for key in ('ordinal', 'exit', 'xml_bytes', 'log_bytes'))
        assert type(stage['error']) is bool and (not stage['error'] or stage['exit'])
        assert 0 < stage['xml_bytes'] <= 1048576 and type(stage['seconds']) in (float, int)
        assert 0 < stage['seconds'] <= 780 and 0 < stage['log_bytes'] <= 1048576
        span = Decimal(str(stage['seconds'])) * 1_000_000_000
        assert span == int(span)
        total_ns += int(span)
        assert type(stage['pid']) is int and type(stage['start']) is int
        assert stage['pid'] > 0 and stage['start'] > 0
        if i:
            assert stage['start'] > stages[0]['start'] and stage['pid'] != stages[0]['pid']
        hashes(stage['log_sha256'], stage['xml_sha256'], stage['python'])
        assert stage['exit'] == (code if failed and i == len(stages) - 1 else 0)
        name = node + '.xml'
        expected.add(name)
        xml = files[name]
        assert xml == junit(node, stage['exit'], stage['error'])
        if stage['exit']:
            continue
        expected.add(node + '.json')
        raw = files[node + '.json']
        row = receipt(raw)
        positive(row, i, sha)
        assert row['python'] == stage['python']
        if i:
            assert all(row[k] == source[k] for k in ('python', 'stubs', 'cli', 'seal', 'handoff', 'names', 'links'))
            # The parent changes paths, but the shim binds only source, CLI and Python.
            assert row['parent'] != source['parent'] and row['shim'] == source['shim']
            assert row['plan'] == source['plan']
            assert row['attempts'][0] == source['attempts'][0]
            assert row['attempts'][1] == dict(source['attempts'][1], status='consumed', reply=4)
        else:
            source = row
    assert total_ns <= window_ns <= 780_000_000_000, 'serial parents exceed work'
    assert set(files) == expected
    return manifest


def failure_record(stages: list, code: int, phase: str, attempt: dict | None, faults: list,
                   *, wait_ns: int | None = None) -> dict:
    good = [row for row in stages if not row['exit']]
    ordinal = len(good) + 1
    missing = [node + ext for i, node in enumerate(NODES) for ext, count in
               (('.xml', len(stages)), ('.json', len(good))) if i >= count]
    return dict(phase=phase, ordinal=ordinal, exit=code, attempt=attempt, faults=faults, xml=phase == 'xml',
                **({'wait_ns':wait_ns} if phase == 'wait' else {}),
                last_good=digest(encoded(good[-1])) if good else None, missing=missing,
                unattempted=NODES[len(good) + int(attempt is not None):])


def raw_case(raw: bytes, node: str, code: int) -> bool:
    assert 0 < len(raw) <= 1048576
    text = raw.decode('utf-8')
    assert '<!' not in text and '\0' not in text
    root = ET.fromstring(text)
    if root.tag == 'testsuites':
        suite, = root
    else:
        suite = root
    assert suite.tag == 'testsuite'
    case, = suite
    assert case.tag == 'testcase' and case.get('classname') == CLASS and case.get('name') == node
    outcomes = [c.tag for c in case]
    assert outcomes in (['failure'], ['error']) if code else not outcomes
    assert all(len(c) == 0 for c in case)
    counts = dict(tests=1, skipped=0, failures=outcomes.count('failure'), errors=outcomes.count('error'))
    for key, value in counts.items():
        assert suite.get(key) == str(value)
        if root is not suite and key in root.attrib:
            assert root.get(key) == str(value)
    return bool(counts['errors'])


def junit(node: str, code: int, error: bool = False) -> bytes:
    suite = ET.Element('testsuite', tests='1', skipped='0', errors=str(int(error)),
                       failures=str(int(bool(code) and not error)))
    case = ET.SubElement(suite, 'testcase', classname=CLASS, name=node)
    if code:
        ET.SubElement(case, 'error' if error else 'failure', type='workload_failed')
    return ET.tostring(suite)


def peers() -> set[int]:
    return {int(p.name) for p in Path('/proc').glob('[0-9]*')} - {1, os.getpid()}


def interpreter_digest(log: bytes, source: Path, sha: str) -> str:
    """Check the single parent observation among uv and pytest output."""
    observations = []
    for line in log.splitlines():
        if not line.lstrip().startswith(b'{'):
            continue
        record = json.loads(line, object_pairs_hook=unique)
        if record.get('kind') == 'integration-parent-interpreter':
            observations.append(record)
    if len(observations) != 1:
        raise ValueError('expected one parent interpreter observation')

    python = Path(sys.executable).resolve(strict=True)
    checksum = digest(python.read_bytes())
    expected = dict(kind='integration-parent-interpreter', source=str(source), revision=sha,
                    binding=dict(executable=str(python), sha256=checksum, prefix=sys.prefix,
                                 version=list(sys.version_info[:3])))
    # Compare closed shapes and JSON types, including integer version components.
    if encoded(observations[0]) != encoded(expected):
        raise ValueError('parent interpreter binding mismatch')
    return checksum



ROLES = ('before','absent','returned','edited','task','complete','cancelled','eligible','spent','order','web-v1','delivery')
VECTORS = {
    'qualification': (('S-produce-qualification', NODES[0]), ('S-boot', NODES[1])),
    'feature': (('S-produce-transfer', NODES[0]), ('C', 'test_delivery_fresh'),
                ('C', 'test_delivery_upgraded'), ('C', 'test_real_input'), ('S-diagnostic', NODES[1])),
}


def capacity(databases: tuple | list = ()) -> list[int]:
    """Charge retained I1 trees and open pages at both parent boundaries."""
    roots = [ROOT/name for name in ('originals','history','web')]
    count = used = 0
    def charge(info: os.stat_result) -> None:
        nonlocal count, used
        count += 1
        assert info.st_size <= 8 << 20
        # Include metadata and short links even when st_blocks is zero.
        used += max(4096, info.st_blocks*512, (info.st_size+4095)//4096*4096)
        assert count <= 8000 and used <= 170 << 20

    for root in roots:
        if root.exists():
            assert root.resolve(strict=True) == root
            charge(root.lstat())
            for path in root.rglob('*'):
                charge(path.lstat())
    for fd in Path('/proc/self/fd').iterdir():
        try:
            target = Path(os.readlink(fd))
            if any(target.is_relative_to(p) for p in roots) and not fd.stat().st_nlink:
                charge(fd.stat())
        except FileNotFoundError:
            continue
    for db in databases:
        with db.coherent_read_view():
            pages = db.execute('PRAGMA page_count').fetchone()[0]
            size = db.execute('PRAGMA page_size').fetchone()[0]
            assert pages*size <= 8 << 20
            used += pages*size
    assert used <= 170 << 20
    free = os.statvfs(ROOT)
    assert free.f_bavail*free.f_frsize >= 86 << 20 and free.f_favail >= 1000
    return [count,used]


SOURCE_ROOT = Path('/source')
CANDIDATE_ROOT = Path('/scratch/candidate')
OPERATIONS = ('capture-before','reject-two','return-two','Willow-retire-Rowan','task-Sam-Cedar',
              'finished','cancelled','hold-first','retry-hold','mixed-order','five-renames','queued-2-3')


def specimens() -> list:
    return [[name, ['alpha','beta'] if i >= 10 else ['scratch'] if i >= 5 else ['alpha'], operation]
            for i,(name,operation) in enumerate(zip(ROLES,OPERATIONS,strict=True))]


def inputs(root: Path) -> dict:
    return {name:digest(read(root/name)) for name in
            ('uv.lock','web/package-lock.json',str(PENDING),'scripts/fixtures/workflow-pin-history.json.xz')}


def expected_stage(entry: dict) -> dict:
    root = SOURCE_ROOT if entry['root']=='source' else CANDIDATE_ROOT
    return dict(descriptor=digest(encoded(entry)),specimens=specimens(),inputs=inputs(root),
                build=build_identity(root/'web/dist'),previous=entry['previous'],tools=entry['tools'])


def inventory(root: Path, *, boundary: Path | None = None, inert: bool = False) -> dict:
    """Walk physical entries, including SQLite sidecars and the canonical store."""
    result = {}
    assert root.resolve(strict=True) == root
    for path in [root, *sorted(root.rglob('*'))]:
        info = path.lstat()
        assert info.st_uid == os.getuid()
        data = None
        if stat.S_ISLNK(info.st_mode):
            data = os.readlink(path)
            assert not os.path.isabs(data)
            if not inert and '_terminated' not in path.relative_to(root).parts:
                assert path.resolve(strict=True).is_relative_to(boundary or root)
        elif stat.S_ISREG(info.st_mode):
            assert info.st_nlink == 1 and info.st_size <= 8 * 1024**2
            data = digest(path.read_bytes())
        else:
            assert stat.S_ISDIR(info.st_mode)
        result[str(path.relative_to(root))] = [info.st_mode, None if stat.S_ISDIR(info.st_mode) else info.st_size, data]
    return result


def enrolled_instructions(workspace: Path) -> bytes:
    assert workspace.is_dir() and workspace.resolve(strict=True) == workspace
    assert os.readlink(workspace/'CLAUDE.md') == 'AGENTS.md'
    return read(workspace/'AGENTS.md')


def workspace_inventory(actual: dict, instructions: bytes, packages: dict) -> None:
    """Compare detached observations. Neither managed root is the reference."""
    assert actual['AGENTS.md'] == instructions
    assert actual['CLAUDE.md'] == 'AGENTS.md'
    for root in ('.agents', '.claude'):
        assert actual[root] == packages


def specimen_files(role: str, orgs: list, root: Path) -> dict:
    """Check the entire physical layout without opening SQLite."""
    directory = root / 'runtime/orgs'
    if (not directory.is_dir() or directory.resolve() != directory
            or sorted(p.name for p in directory.iterdir()) != orgs):
        raise ValueError('specimen orgs', role)
    paths = {slug: directory/slug/'happyranch.db' for slug in orgs}
    if set(root.rglob('happyranch.db')) != set(paths.values()):
        raise ValueError('specimen databases', role)
    files = {}
    for slug, path in paths.items():
        assert path.resolve(strict=True) == path
        assert not os.path.lexists(str(path)+'-journal')
        for suffix in ('-wal', '-shm'):
            sidecar = Path(str(path)+suffix)
            if os.path.lexists(sidecar):
                assert stat.S_ISREG(sidecar.lstat().st_mode) and sidecar.stat().st_nlink == 1
                assert suffix != '-wal' or sidecar.stat().st_size == 0
        files[slug] = digest(read(path))
    return files


def sealed_inputs() -> tuple[str, str]:
    raw = read(ROOT/'handoff.json')
    body = json.loads(raw,object_pairs_hook=unique)
    assert set(body) == {'seals','parent','tree','thread','bodies','queued'}
    parent = Path(body['parent'])
    assert parent.is_absolute() and not parent.exists() and not parent.is_symlink()
    assert {p.name for p in (ROOT/'history').iterdir()} == set(ROLES[:10])
    observations = []
    for (role, orgs, operation), (name, seal) in zip(specimens(),body['seals'],strict=True):
        assert name == role and set(seal) == {'orgs','tree'} and sorted(seal['orgs']) == orgs
        hashes(*seal['orgs'].values())
        directory = ROOT if role=='delivery' else ROOT/'web' if role=='web-v1' else ROOT/'history'/role
        root = directory/'sealed'
        files = specimen_files(role, orgs, root)
        observations.append([role, operation, files, seal['orgs']])
        assert digest(encoded(inventory(root))) == seal['tree']
    if read(ROOT/'observations.json',65536) != encoded(observations):
        raise ValueError('closed specimen binding')
    assert digest(encoded(body['tree'])) == body['seals'][-1][1]['tree']
    return digest(raw),digest(body['parent'].encode())


def return_set() -> tuple[str, dict]:
    raw = read(stage_dir(4)/'return.json',65536)
    cert = receipt(raw)
    assert set(cert) == {'v1','v2','twin'} and cert['v2'] == cert['twin']
    for name in ('v1','v2','twin'):
        path = stage_dir(5)/(name+'.db')
        assert digest(read(path)) == cert[name]
        assert not any(os.path.lexists(str(path)+suffix) for suffix in ('-wal','-shm','-journal'))
    return digest(raw),cert


def diagnostic_version(path: Path, expected: int) -> None:
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True,timeout=0)) as db:
        assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        if db.execute('SELECT * FROM identity_name_schema').fetchall() != [(1,expected,'alpha')]:
            raise ValueError('diagnostic version')


def diagnostic_inputs() -> dict:
    # Authenticate all three byte images and the fourth controller closure
    # before opening even the v1 positive. A readable v1 substitute fails here.
    certificate,cert = return_set()
    completed = read(stage_dir(4)/'receipt.json')
    assert digest(completed) == receipt(read(ROOT/'closed-04.json'))['receipt']
    raw = read(stage_dir(4)/'outcome.json')
    assert digest(raw) == receipt(completed)['outcome']
    assert receipt(raw)['certificate'] == certificate
    for name,version in (('v1',1),('v2',2),('twin',2)):
        diagnostic_version(stage_dir(5)/(name+'.db'),version)
    return cert


def predecessor(entry: dict, seal: str, parent: str) -> dict:
    i,node = entry['ordinal'],entry['node']
    directory = stage_dir(i)
    wait = receipt(read(directory/'wait.json'))
    assert set(wait) == {'pid','start','exit'} and all(type(v) is int for v in wait.values())
    assert wait['exit'] == 0 and min(wait['pid'],wait['start']) > 0
    xml = read(ROOT/(node+'.xml'),1048576)
    assert not raw_case(xml,node,0)
    log = read(directory/'parent.log',1048576)
    expected = expected_stage(entry)
    assert read(directory/'expected.json') == encoded(expected)
    assert read(directory/'once') == expected['descriptor'].encode()
    if entry['role'] == 'C':
        raw = read(directory/'outcome.json',65536)
        outcome = receipt(raw)
        home = receipt(read(directory/'parent.json'))
        expired = Path(home['root'])
        assert set(home) == {'root'} and expired.is_absolute() and not os.path.lexists(expired)
        certificate = return_set()[0] if i==4 else None
        assert outcome == dict(node=node,descriptor=expected['descriptor'],handoff=seal,
                               parent=digest(str(expired).encode()),
                               build=expected['build'],certificate=certificate)
    else:
        raw = read(ROOT/('source.json' if i==1 else 'reader.json'),65536)
        outcome = json.loads(raw,object_pairs_hook=unique)
        positive(outcome,i-1,entry['source'])
        assert outcome['handoff'] == seal
        if i==1:
            assert outcome['parent'] == parent
    return dict(descriptor=expected['descriptor'],handoff=seal,wait=wait,xml=digest(xml),
                log=digest(log),outcome=digest(raw),build=expected['build'],inputs=digest(encoded(expected)))


def descriptor(authority: dict, ordinal: int, previous: str, seal: str | None) -> dict:
    assert set(authority) == set('objective run job attempt source candidate source_tree candidate_tree admission tools'.split())
    objective = authority['objective']
    assert objective in VECTORS
    for key in ('run','job','attempt'):
        assert type(authority[key]) is int and authority[key] > 0
    assert authority['attempt'] == 1
    for key in ('source','candidate','source_tree','candidate_tree'):
        assert re.fullmatch('[0-9a-f]{40}', authority[key])
    for key in ('','_tree'):
        assert (authority['source'+key] == authority['candidate'+key]) == (objective == 'qualification')
    hashes(authority['admission'], authority['tools'], previous)
    assert type(ordinal) is int and 1 <= ordinal <= len(VECTORS[objective])
    if ordinal == 1:
        assert previous == authority['admission'] and seal is None
    else:
        hashes(seal)
    role, node = VECTORS[objective][ordinal-1]
    local = CANDIDATE_ROOT if role == 'C' else SOURCE_ROOT
    return dict(authority, version=1, ordinal=ordinal, role=role, node=node, previous=previous,
                specimens=digest(encoded(specimens())), inputs=digest(encoded(inputs(local))),
                build=build_identity(local/'web/dist'), output='return' if ordinal==4 else node,
                root='candidate' if role == 'C' else 'source', handoff=seal, roles=ROLES)


def resolve_stage(raw: bytes, authority: dict, ordinal: int, previous: str, seal: str | None) -> str:
    expected = descriptor(authority, ordinal, previous, seal)
    if raw != encoded(expected):
        raise ValueError('stage binding')
    return expected['role']


def stage_dir(ordinal: int) -> Path:
    return ROOT / 'stages' / f'{ordinal:02d}'


def enter(node: str, sha: str) -> str:
    authority = receipt(read(ROOT / 'authority.json', 65536))
    assert authority['source'] == sha == git('rev-parse','HEAD')
    assert authority['source_tree'] == git('rev-parse',sha+'^{tree}')
    assert Path.cwd() == SOURCE_ROOT
    last,pids = 0,set()
    vector = VECTORS[authority['objective']]
    ordinal = 1 if node == NODES[0] else len(vector)
    assert vector[ordinal-1][1] == node
    previous, seal = authority['admission'], None
    assert sorted(p.name for p in (ROOT/'stages').iterdir()) == [f'{i:02d}' for i in range(1,ordinal+1)]
    for i in range(1,ordinal+1):
        directory = stage_dir(i)
        assert directory.resolve(strict=True) == directory
        raw = read(directory/'descriptor.json',65536)
        role = resolve_stage(raw,authority,i,previous,seal)
        entry = receipt(raw)
        assert read(directory/'expected.json') == encoded(expected_stage(entry))
        if i == ordinal:
            assert not any(os.path.lexists(directory/name) for name in
                           ('wait.json','parent.log','receipt.json','outcome.json','return.json'))
            assert not os.path.lexists(ROOT/f'closed-{i:02d}.json')
            with (directory/'once').open('xb') as marker:
                marker.write(digest(raw).encode())
            return role
        if i == 1:
            seal,parent = sealed_inputs()
        completed = read(directory/'receipt.json',65536)
        actual = predecessor(entry,seal,parent)
        assert completed == encoded(actual)
        # The controller writes this independently of the child after wait,
        # home removal and inspection. Rehashing a child chain is insufficient.
        closure = receipt(read(ROOT/f'closed-{i:02d}.json'))
        if closure['observations'] != digest(read(ROOT/'observations.json',65536)):
            raise ValueError('controller specimen binding')
        assert encoded(closure) == encoded(dict(receipt=digest(completed),wait=actual['wait'],
                                                handoff=seal,closed=True,ordinal=i,
                                                observations=closure['observations']))
        assert actual['wait']['start'] > last and actual['wait']['pid'] not in pids
        last = actual['wait']['start']
        pids.add(actual['wait']['pid'])
        previous = digest(completed)
    raise AssertionError('empty vector')


def build_identity(directory: Path) -> str:
    assert directory.resolve(strict=True) == directory.absolute()
    read(directory/'index.html')
    paths = sorted(directory.rglob('*'))
    assert paths and len(paths) <= 14000
    values = []
    for path in paths:
        assert not path.is_symlink()
        if not path.is_dir():
            values.append([str(path.relative_to(directory)), digest(read(path))])
    assert values
    return digest(encoded(values))


def wait_parent(child: subprocess.Popen, stamp: int) -> dict:
    status = child.wait()
    return dict(pid=child.pid, start=stamp, exit=status if status >= 0 else 128-status)


def retain_wait(directory: Path, attempt: dict, log: bytes, faults: list) -> None:
    with (directory/'wait.json').open('xb') as stream:
        stream.write(encoded(attempt))
    with (directory/'parent.log').open('xb') as stream:
        stream.write(log)
    try:
        capacity()
    except Exception:
        faults.append('wait_capacity')


def parent_xml(node: str, code: int) -> tuple[bytes, bool] | None:
    path = ROOT/(node+'.xml')
    if code and not os.path.lexists(path):
        return None
    raw = read(path, 1048576)
    return raw, raw_case(raw, node, code)


def finalize(sha: str, tree: str, stages: list, code: int, phase: str, attempt: dict | None,
             faults: list, closed: bool, *, wait_ns: int | None = None) -> int:
    try:
        capacity()
    except Exception:
        faults.append('final_capacity')
    if faults or not closed:
        code = code or 125
    try:
        if phase == 'started':
            raise ValueError('unverified parent')
        result = dict(sha=sha, tree=tree, exit=code, stages=stages, closed=closed, missing=NODES[len(stages):])
        if code:
            failure = failure_record(stages, code, phase, attempt, faults, wait_ns=wait_ns)
            (OUT / 'failure.json').write_bytes(encoded(failure))
        (OUT / 'result.json').write_bytes(encoded(result))
        files = {p.name: read(p, 65536) for p in OUT.iterdir()}
        verify(files, sha, code, tree)
        with (ROOT/'manifest.json').open('xb') as manifest:
            manifest.write(encoded({k: [len(v), digest(v)] for k, v in files.items()}))
    except Exception as error:
        # No manifest for a torn prefix. Keep only safe diagnostics and the
        # actual wait, even when the evidence volume itself cannot be written.
        code = code or 125
        faults.append('finalization')
        try:
            detail = failure_record(stages, code, phase, attempt, faults, wait_ns=wait_ns)
            detail.update(error=type(error).__name__, stages=stages,
                          xml_present=[os.path.lexists(ROOT/(node+'.xml')) for node in NODES])
            # Required projections can be missing even when raw XML is present.
            del detail['xml']
            (ROOT/'incomplete.json').write_bytes(encoded(detail))
        except Exception:
            print('incomplete parent proof', file=sys.stderr)
    return code


def run(sha: str, authority: dict) -> int:
    tree = clean(sha)
    assert os.environ['HAPPYRANCH_TEST_REAL_PLATFORM'] == '1'
    assert sys.version_info[:2] == (3, 14) and sys.prefix == '/source/.venv'
    assert os.getuid() == os.getgid() == 1000 and not peers()
    ROOT.mkdir(mode=0o700)
    (ROOT / 'admission').write_text(sha)
    assert authority['objective'] == 'qualification' and authority['source'] == sha
    assert authority['source_tree'] == tree
    (ROOT/'authority.json').write_bytes(encoded(authority))
    (ROOT/'stages').mkdir()
    previous = authority['admission']
    seal = None
    build = build_identity(Path('/source/web/dist'))
    stages = []
    code = 0
    attempt = None
    phase = 'before'
    wait_ns = None
    faults = []
    try:
        for i, node in enumerate(NODES):
            start = time.monotonic_ns()
            directory = stage_dir(i+1)
            directory.mkdir(mode=0o700)
            entry = encoded(descriptor(authority,i+1,previous,seal))
            with (directory/'descriptor.json').open('xb') as descriptor_file:
                descriptor_file.write(entry)
            with (directory/'expected.json').open('xb') as expected_file:
                expected_file.write(encoded(expected_stage(receipt(entry))))
            capacity()
            assert build_identity(Path('/source/web/dist')) == build
            xml = ROOT / (node + '.xml')
            nodeid = MODULE + '::' + node
            args = ['uv', 'run', '--frozen', '--no-sync', 'python', 'tests/helpers/integration_parent.py',
                    '--', 'pytest', '-m', 'integration', nodeid, '-q', '--tb=no', '--show-capture=no',
                    '-o', 'tmp_path_retention_policy=all', '--basetemp=' + str(ROOT / node), '--junitxml=' + str(xml)]
            assert not xml.exists() and not (ROOT / node).exists()
            with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
                phase = 'started'
                stamp = int(Path(f'/proc/{child.pid}/stat').read_text().rsplit(')', 1)[1].split()[19])
                log = child.stdout.read(1048577)
                if len(log) > 1048576:
                    child.terminate()
                    raise RuntimeError('parent output cap')
                attempt = wait_parent(child, stamp)
                code = attempt['exit']
            retain_wait(directory, attempt, log, faults)
            observed_xml = parent_xml(node, code)
            if observed_xml is None:
                phase = 'wait'
                wait_ns = time.monotonic_ns() - start
                break
            raw, error = observed_xml
            checksum = digest(raw)
            assert not peers() and clean(sha) == tree
            python = interpreter_digest(log, Path('/source'), sha)
            assert read(xml, 1048576) == raw
            if not code:
                assert build_identity(Path('/source/web/dist')) == build
                assert read(directory/'descriptor.json') == entry and (directory/'once').is_file()
                assert read(ROOT/'authority.json') == encoded(authority)
                row = json.loads(read(ROOT / (node.removeprefix('test_v1_') + '.json')), object_pairs_hook=unique)
                positive(row, i, sha)
                observed = digest(read(ROOT/'handoff.json'))
                if i:
                    assert observed == seal
                seal = observed
                assert row['handoff'] == seal
                checked, parent = sealed_inputs()
                assert checked == seal
                actual = predecessor(receipt(entry),seal,parent)
                assert actual['wait'] == attempt and actual['log'] == digest(log) and actual['xml'] == checksum
                complete = encoded(actual)
                with (ROOT/f'closed-{i+1:02d}.json').open('xb') as proof:
                    proof.write(encoded(dict(receipt=digest(complete),wait=attempt,handoff=seal,
                                             observations=digest(read(ROOT/'observations.json',65536)),
                                             closed=True,ordinal=i+1)))
                with (directory/'receipt.json').open('xb') as out:
                    out.write(complete)
                previous = digest(complete)
                (OUT / (node + '.json')).write_bytes(encoded(row))
            (OUT / xml.name).write_bytes(junit(node, code, error))
            stages.append(dict(node=nodeid, ordinal=i+1, **attempt, error=error, xml_bytes=len(raw),
                               log_bytes=len(log), log_sha256=digest(log), xml_sha256=checksum,
                               seconds=(time.monotonic_ns() - start) / 1_000_000_000, python=python))
            if code:
                phase = 'xml'
                break
            attempt = None
            phase = 'post' if len(stages) == len(NODES) else 'before'
            if faults:
                break
        assert clean(sha) == tree
    except Exception:
        faults.append('validation')
        code = code or 125
    try:
        closed = not peers()
    except Exception:
        closed = False
    code = finalize(sha, tree, stages, code, phase, attempt, faults, closed, wait_ns=wait_ns)
    if not code:
        group = Path('/sys/fs/cgroup')
        def counter(name, field=None):
            text = (group/name).read_text()
            return int(text if field is None else dict(line.split() for line in text.splitlines())[field])
        shm = os.statvfs('/dev/shm')
        print(json.dumps([counter('memory.current'), counter('memory.peak'), counter('memory.stat','file'),
                          counter('memory.stat','shmem'), counter('memory.events','oom'),
                          counter('memory.events','oom_kill'), counter('pids.current'), counter('pids.peak'),
                          counter('cpu.stat','usage_usec'), shm.f_bavail*shm.f_frsize]))
    return code


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit(125)
    sys.exit(run(sys.argv[1], receipt(sys.argv[2].encode())))
