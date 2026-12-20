"""Fixed offline workload and closed receipt schema. No pytest imports here."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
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
    'runtime': '84baebb6e47264ced9b56adcb3e0937f68b2e795',
    'cli': '3b5dc1e65e981bc2b3b67826fdc0ea91222fb449',
    'web': 'aab2fee77517b7b40c858bf5ff016d00f44e5cdf',
    'runtime/skills/bundled': '4d69d13dc2bee89339d2bab0c4fd343614e6b859',
    'tests/helpers/integration_parent.py': 'afe8622e6f8c9b7c286fcab31584556decabf6ad',
    'tests/helpers/integration_stub_guard': '8c55b3d6549c8f1e39c52e13b8d206a54db2c7f7',
    'tests/helpers/identity_names/naming-v1.sql': '08caceebc3f7f26d1be70af19023a94923cb9c78',
    'scripts/fixtures/naming_structural_admission/naming-v1.sql': '08caceebc3f7f26d1be70af19023a94923cb9c78',
}


def git(*args: str) -> str:
    return subprocess.check_output(['git', *args], text=True, timeout=10).strip()


def clean(sha: str) -> str:
    assert git('rev-parse', 'HEAD') == sha and not git('status', '--porcelain')
    assert git('rev-parse', *('HEAD:' + key for key in PINS)).splitlines() == list(PINS.values())
    return git('rev-parse', 'HEAD^{tree}')


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def read(path: Path) -> bytes:
    info = path.lstat()
    assert path.is_file() and not path.is_symlink() and info.st_nlink == 1 and 0 < info.st_size <= 8 * 1024**2
    return path.read_bytes()


def hashes(*values: str) -> None:
    assert all(re.fullmatch('[a-f0-9]{64}', value) for value in values)


def positive(row: dict, index: int, sha: str) -> None:
    """Closed allowlist before copying anything out of the work namespace."""
    assert set(row) == set('sha python parent shim stubs cli denials boots delivery plan witness attempts names links seal handoff'.split())
    assert row['sha'] == sha and row['denials'] == 6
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
        assert boot['closed'] is True and 0 < boot['port'] <= 65535
        assert boot['backend'] in ('macos-process-group', 'linux-systemd-cgroup-v2')
        pid(boot['wrapper'])
        pid(boot['daemon'])
    delivery = row['delivery']
    assert set(delivery) == set('kind stub plan callback thread link start end ack exit body agent org'.split())
    assert (delivery['kind'], delivery['agent'], delivery['org']) == ('delivery', 'wellness_consultant', 'alpha')
    assert delivery['exit'] == 0 and delivery['ack'] == index
    for key in ('stub', 'plan', 'callback'):
        pid(delivery[key])
    first, second = row['attempts']
    assert first['link'] != second['link'] and first['body'] != second['body']
    for i, attempt in enumerate(row['attempts']):
        assert set(attempt) == set('thread start end link status reply body'.split())
        assert re.fullmatch(r'THR-[0-9]+', attempt['thread']) and attempt['thread'] == delivery['thread']
        hashes(attempt['link'], attempt['body'])
        assert (attempt['start'], attempt['end']) == (1 + i, 1 + 2 * i)
        assert (attempt['status'], attempt['reply']) == (('consumed', 2 + 2*i) if i <= index else ('pending', None))
    assert all(delivery[k] == row['attempts'][index][k] for k in ('start', 'end', 'body', 'link'))


def verify(files: dict[str, bytes], sha: str, code: int, tree: str) -> dict:
    manifest = json.loads(files['result.json'])
    assert files['result.json'] == encoded(manifest)
    assert set(manifest) == {'sha', 'tree', 'exit', 'stages', 'missing', 'closed'}
    assert (manifest['sha'], manifest['tree'], manifest['exit'], manifest['closed']) == (sha, tree, code, True)
    expected = {'result.json', 'evidence-sentinel'}
    assert files['evidence-sentinel'] == sha.encode()
    stages = manifest['stages']
    assert 1 <= len(stages) <= 2 and (code or len(stages) == 2)
    assert manifest['missing'] == list(NODES[len(stages):])
    for i, stage in enumerate(stages):
        node = NODES[i]
        assert set(stage) == set('node ordinal exit log_bytes log_sha256 xml_sha256 seconds python pid start'.split())
        assert stage['node'] == MODULE + '::' + node and stage['ordinal'] == i + 1
        assert 0 < stage['seconds'] <= 780 and 0 < stage['log_bytes'] <= 1048576
        assert type(stage['pid']) is int and type(stage['start']) is int
        assert stage['pid'] > 0 and stage['start'] > 0
        if i:
            assert stage['start'] > stages[0]['start'] and stage['pid'] != stages[0]['pid']
        hashes(stage['log_sha256'], stage['xml_sha256'], stage['python'])
        assert stage['exit'] == (code if i == len(stages) - 1 else 0)
        name = node + '.xml'
        expected.add(name)
        xml = files[name]
        assert xml == junit(node, stage['exit'])
        if stage['exit']:
            continue
        expected.add(node + '.json')
        raw = files[node + '.json']
        row = json.loads(raw)
        assert encoded(row) == raw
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
    assert sum(stage['seconds'] for stage in stages) <= 780
    assert set(files) == expected
    return manifest


def junit(node: str, code: int) -> bytes:
    # Emit only a verified projection. The original may contain raw captured logs.
    suite = ET.Element('testsuite', tests='1', skipped='0', errors='0', failures=str(int(bool(code))))
    case = ET.SubElement(suite, 'testcase', classname=CLASS, name=node)
    if code:
        ET.SubElement(case, 'failure', type='workload_failed')
    return ET.tostring(suite)


def peers() -> set[int]:
    return {int(p.name) for p in Path('/proc').glob('[0-9]*')} - {1, os.getpid()}


def interpreter_digest(log: bytes, source: Path, sha: str) -> str:
    """Check the single parent observation among uv and pytest output."""
    def unique(pairs: list[tuple[str, object]]) -> dict:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('duplicate parent JSON key')
        return result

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


def run(sha: str) -> int:
    tree = clean(sha)
    assert os.environ['HAPPYRANCH_TEST_REAL_PLATFORM'] == '1'
    assert sys.version_info[:2] == (3, 14) and sys.prefix == '/source/.venv'
    assert os.getuid() == os.getgid() == 1000 and not peers()
    ROOT.mkdir(mode=0o700)
    (ROOT / 'admission').write_text(sha)
    stages = []
    code = 0
    for i, node in enumerate(NODES):
        start = time.monotonic()
        xml = ROOT / (node + '.xml')
        nodeid = MODULE + '::' + node
        args = ['uv', 'run', '--frozen', '--no-sync', 'python', 'tests/helpers/integration_parent.py',
                '--', 'pytest', '-m', 'integration', nodeid, '-q', '--tb=no', '--show-capture=no',
                '-o', 'tmp_path_retention_policy=all', '--basetemp=' + str(ROOT / node), '--junitxml=' + str(xml)]
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
            stamp = int(Path(f'/proc/{child.pid}/stat').read_text().rsplit(')', 1)[1].split()[19])
            log = child.stdout.read(1048577)
            if len(log) > 1048576:
                child.terminate()
                raise RuntimeError('parent output cap')
            code = child.wait()
        try:
            assert not peers() and clean(sha) == tree
            python = interpreter_digest(log, Path('/source'), sha)
            raw = read(xml)
            case, = ET.fromstring(raw).iter('testcase')
            assert case.get('classname') == CLASS and case.get('name') == node
            assert case.find('skipped') is None and bool(code) == any(c.tag in ('failure', 'error') for c in case)
            if not code:
                row = json.loads(read(ROOT / (node.removeprefix('test_v1_') + '.json')))
                positive(row, i, sha)
                (OUT / (node + '.json')).write_bytes(encoded(row))
            (OUT / xml.name).write_bytes(junit(node, code))
            stages.append(dict(node=nodeid, ordinal=i+1, exit=code, pid=child.pid, start=stamp,
                               log_bytes=len(log), log_sha256=digest(log), xml_sha256=digest(raw),
                               seconds=time.monotonic() - start, python=python))
            result = dict(sha=sha, tree=tree, exit=code, stages=stages, closed=True, missing=NODES[i+1:])
            (OUT / 'result.json').write_bytes(encoded(result))
        except Exception:
            return code or 125
        if code:
            return code
    return code


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit(125)
    sys.exit(run(sys.argv[1]))
