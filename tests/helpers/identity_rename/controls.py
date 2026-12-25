"""Finite interpreter and disposal controls. File stand-ins cannot certify Docker teardown."""
from __future__ import annotations

import ast
from typing import Callable
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

import hosted
import work
from work import MODULE, NODES, digest, encoded, git, interpreter_digest, junit


class Resources(hosted.Operation):
    """Isolate the Docker transport. Run the real closure, export and removal gates."""

    def __init__(self, root: Path, fault: str, status: int) -> None:
        self.root = root
        self.fault = fault
        self.running = True
        self.status = status
        self.copied = False
        super().__init__(dict(sha=git('rev-parse', 'HEAD'), tree=git('rev-parse', 'HEAD^{tree}'),
                              run=1, deadline=int(time.time())+120))
        for key in ('init', 'prepare', 'work', 'holder'):
            self.ids[key] = digest(key.encode())
            self.record['stages'][key] = dict(code=status if key == 'work' else 0, name=self.tag+'-'+key, peak_error=False)
        for name in [*self.ids.values(), *self.volumes.values()]:
            (root / name).touch(exist_ok=False)
        self.record['stages']['holder']['live'] = [1, 'start']
        self.record['storage'] = {key: self.volume(key) for key in self.volumes}
        h = digest(b'control')
        self.record['stages']['prepare']['tools'] = {'.venv/bin/python': h}
        self.raw = junit(NODES[0], status)
        self.files = {'evidence-sentinel': self.sha.encode(), NODES[0]+'.xml': self.raw}
        attempt = dict(exit=status, pid=2, start=1)
        stage = dict(node=MODULE+'::'+NODES[0], ordinal=1, seconds=1, **attempt,
                     python=h, log_bytes=7, log_sha256=h, xml_sha256=digest(self.raw),
                     xml_bytes=len(self.raw), error=False)
        self.files['result.json'] = encoded(dict(sha=self.sha, tree=self.tree, exit=status,
            closed=True, stages=[stage], missing=[NODES[1]]))
        if status:
            self.files['failure.json'] = encoded(work.failure_record([stage], status, 'xml', attempt))
            self.fail(status, 'control child')

    def inspect(self, key: str) -> dict:
        assert (self.root / self.ids[key]).is_file()
        running = (key == 'holder' and self.running) or (key == 'work' and self.fault == 'stop')
        return dict(Status='running' if running else 'exited', Running=running, Pid=int(running),
                    StartedAt='start', ExitCode=self.record['stages'][key]['code'], OOMKilled=False, Error='')

    def binary(self, path: str, cap: int) -> bytes:
        self.copied = True
        name = Path(path).name
        if name == 'manifest.json':
            return encoded({k: [len(v), digest(v)] for k, v in self.files.items()})
        if name == 'wait.json':
            return encoded(dict(exit=self.status, pid=2, start=1))
        if name == 'parent.log':
            return b'control'
        if path.startswith('/scratch/'):
            return self.raw.replace(b'tests=', b'testy=') if self.fault == 'raw' else self.raw
        value = self.files[name]
        assert len(value) <= cap
        if self.fault == 'digest' and name == 'result.json':
            return value[:-1] + b'!'
        return value

    def docker(self, *args: str, **kwargs: object) -> str:
        if args[0] == 'exec':
            assert self.running and args[1] == self.ids['holder']
            if args[4] == hosted.SPACE:
                return '[[1,1],[1,1]]'
            if args[4] == hosted.PRESSURE:
                return '[1,2,0,0,0,0,1,2,1,1]'
            if args[4] == hosted.RAW_PREFIX:
                return json.dumps([[NODES[0]+'.xml'], ['01']])
            assert args[4] == hosted.INVENTORY
            return json.dumps({name: [len(raw), digest(raw)] for name, raw in self.files.items()})
        if args[0] == 'stop':
            assert args[-1] == self.ids['holder']
            self.running = False
            return args[-1]
        if args[:2] == ('volume', 'inspect'):
            limits = 'size=4g,nr_inodes=200000' if args[-1].endswith('scratch') else 'size=192m,nr_inodes=10000'
            return json.dumps([dict(Name=args[-1], Driver='local', CreatedAt='created', Scope='local',
                                    Labels=dict(owner=self.owner),
                                    Options=dict(device='tmpfs', type='tmpfs', o=limits+',mode=1777'))])
        if args[1] == 'ls':
            if args[0] == 'container' and args[2] != '-aq':
                raise RuntimeError('absence listing excluded stopped containers')
            if self.fault == 'listing':
                raise OSError('injected listing failure')
            name = args[-1].removeprefix('id=').removeprefix('name=^/?').removesuffix('$')
            return name if (self.root / name).exists() else ''
        assert args[0] == 'rm' or args[:2] == ('volume', 'rm')
        assert args[-1] in {*self.ids.values(), *self.volumes.values()}
        (self.root / args[-1]).unlink()
        return args[-1]


def reject(call: Callable, *args: object) -> None:
    try:
        call(*args)
    except (ValueError, AssertionError):
        return
    raise AssertionError('unexpected admission')


def driver_controls() -> None:
    sample = [1,2,0,0,0,0,1,2,1,1]
    for index, value in ((1,64*hosted.MIB),(4,1),(5,1),(7,17),(9,0)):
        altered = sample.copy()
        altered[index] = value
        reject(hosted.pressure, altered, True)
        hosted.pressure(sample, True)
    print('holder memory, OOM, PID and shared memory cuts, restored measurements')
    assert hosted.ENGINE == '28.0.4' and hosted.DRIVER_SIZE == 12079
    assert hosted.DRIVER_SHA256 == '593548632129d72b2fe94724355b5240ea071c040cce654e151455cd807f2bf8'
    assert hosted.DRIVER_URL == ('https://raw.githubusercontent.com/moby/moby/'
                                 '6430e49a55babd9b8f4d08e70ecb2b68900770fe/volume/local/local.go')
    good = b'a' * hosted.DRIVER_SIZE
    bad = good[:-1] + b'b'
    evidence = dict(driver=digest(good), driver_bytes=len(good))
    # Substitute a synthetic reference in this process only. No acquisition or live Docker.
    with patch.object(hosted, 'DRIVER_SHA256', digest(good)):
        for version, data, fields, reason in [
            ('28.0.4-dev', good, evidence, 'engine'),
            ('28.0.4', good[:-1], evidence, 'driver size'),
            ('28.0.4', bad, evidence, 'driver digest'),
            ('28.0.4', bad, dict(evidence, driver=digest(bad)), 'driver digest'),
            ('28.0.4', good, dict(evidence, driver=digest(bad)), 'driver receipt'),
            ('28.0.4', good, dict(evidence, driver_bytes=len(good)-1), 'driver receipt'),
        ]:
            try:
                hosted.check_driver(version, data, fields)
            except ValueError as error:
                assert error.args == (reason,)
            else:
                raise AssertionError(reason)
            hosted.check_driver(hosted.ENGINE, good, evidence)
    print('engine, length, bytes, matching altered receipt, independent receipt and restorations')


def prefixes() -> None:
    sha = git('rev-parse', 'HEAD')
    tree = git('rev-parse', sha+'^{tree}')
    h = digest(b'prefix')
    # File-only observations. No credential, delivery or lifetime authority.
    files = {'evidence-sentinel': sha.encode()}
    stages = []
    attempts = [dict(thread='THR-001', start=i+1, end=2*i+1, link=digest(bytes([i])),
                     status='consumed', reply=2*i+2, body=digest(bytes([i+2]))) for i in range(2)]
    def check(code: int, phase: str, attempt: dict | None) -> None:
        payload = dict(files)
        payload['result.json'] = encoded(dict(sha=sha, tree=tree, stages=stages, exit=code, closed=True,
                                              missing=NODES[len(stages):]))
        if code:
            payload['failure.json'] = encoded(work.failure_record(stages, code, phase, attempt))
            reject(work.verify, {k:v for k,v in payload.items() if k != 'failure.json'}, sha, code, tree)
        reject(work.verify, dict(payload, extra=b'x'), sha, code, tree)
        reject(work.verify, payload, sha, 125, tree)
        work.verify(payload, sha, code, tree)

    for i, node in enumerate(NODES):
        check(19, 'before', None)
        check(19, 'wait', dict(pid=i+2, start=i+1, exit=19))
        raw = junit(node, 0)
        for changed in (raw.replace(b'tests="1"', b'tests="2"'), raw.replace(b'skipped="0"', b'skipped="1"'),
                        raw.replace(node.encode(), b'wrong'), b'<!DOCTYPE x>'+raw, raw + b' ' * 1048576):
            reject(work.raw_case, changed, node, 0)
        assert not work.raw_case(raw, node, 0)
        assert work.raw_case(junit(node, 19, True), node, 19)
        files[node+'.xml'] = raw
        stages.append(dict(node=MODULE+'::'+node, ordinal=i+1, seconds=1, pid=i+2, start=i+1,
                           exit=0, python=h, log_bytes=7, log_sha256=h, xml_sha256=digest(raw),
                           xml_bytes=len(raw), error=False))
        delivery = dict(kind='delivery', stub=[11,1], plan=[12,2], callback=[13,3], ack=i, exit=0,
                        agent='wellness_consultant', org='alpha',
                        **{k:attempts[i][k] for k in ('thread','start','end','link','body')})
        boot = dict(daemon=[1,1], wrapper=[2,2], port=1, backend='macos-process-group', closed=True)
        row = dict(sha=sha, python=h, parent=digest(bytes([i])), shim=h, denials=6, boots=[boot]*(i+1),
                   stubs={k:digest(Path(f'tests/integration/fake_{k}.sh').read_bytes())
                          for k in ('claude','codex','opencode')},
                   cli=digest(Path('cli/main.py').read_bytes()), plan=h, witness=h, links=h, seal=h, handoff=h,
                   delivery=delivery, names=[h,h], attempts=attempts if i else
                   [attempts[0], dict(attempts[1], reply=None, status='pending')])
        files[node+'.json'] = encoded(row)
    check(19, 'post', None)
    check(0, '', None)
    print('raw identity, count, skip, declaration, size, error and complete/before/wait/post prefixes')


def interfaces(root: Path) -> None:
    authority = dict(objective='qualification',run=1,job=2,attempt=1,source='1'*40,candidate='1'*40,
                     source_tree='2'*40,candidate_tree='2'*40,admission='3'*64,tools='4'*64)
    for objective, vector in work.VECTORS.items():
        fields = authority if objective == 'qualification' else dict(authority, objective=objective,
            candidate='5'*40,candidate_tree='6'*40)
        prior = fields['admission']
        for i, (role, node) in enumerate(vector, 1):
            seal = None if i == 1 else '7'*64
            row = work.descriptor(fields, i, prior, seal)
            for change in (dict(ordinal=True),dict(previous='0'*64),dict(extra=True),dict(role='other'),
                           dict(roles=work.ROLES[::-1]),dict(root='bad'),dict(node='test_injected')):
                reject(work.resolve_stage, encoded(row | change), fields, i, prior, seal)
            assert work.resolve_stage(encoded(row), fields, i, prior, seal) == role
            prior = digest(encoded(row))
    reject(work.descriptor, dict(authority, objective='feature'),1,authority['admission'],None)
    directory = root / 'dist'
    directory.mkdir()
    index = directory/'index.html'
    index.write_bytes(b'original')
    original = work.build_identity(directory)
    index.write_bytes(b'modified')
    assert work.build_identity(directory) != original
    index.write_bytes(b'original')
    assert work.build_identity(directory) == original
    print('two and five fixed roles, failed pair and descriptor cuts, changed and restored ignored build')


def dispatch_controls() -> None:
    sha = '1' * 40
    ref = 'refs/heads/task/control'
    env = dict(EXPECTED_SHA=sha, GITHUB_SHA=sha, GITHUB_WORKFLOW_SHA=sha,
               GITHUB_REPOSITORY=hosted.REPO, GITHUB_EVENT_NAME='workflow_dispatch',
               GITHUB_RUN_ATTEMPT='1', GITHUB_REF_TYPE='branch', GITHUB_REF=ref,
               GITHUB_REF_NAME='task/control', GITHUB_WORKFLOW_REF=hosted.REPO + '/' + hosted.WORKFLOW + '@' + ref,
               RUNNER_NAME='control', RUNNER_ENVIRONMENT='github-hosted', RUNNER_ARCH='X64', RUNNER_OS='Linux')
    event = dict(inputs=dict(selection='identity-rename', expected_sha=sha),
                 ref=ref, repository=dict(full_name=hosted.REPO))
    for key in env:
        for value in (('', '2') if key == 'GITHUB_RUN_ATTEMPT' else ('',)):
            try:
                hosted.dispatch(env | {key: value}, event)
            except AssertionError:
                continue
            raise AssertionError('accepted dispatch field ' + key)
    for fields in ({'selection': 'identity-names'}, {'expected_sha': '2' * 40}):
        try:
            hosted.dispatch(env, event | {'inputs': event['inputs'] | fields})
        except AssertionError:
            continue
        raise AssertionError('accepted wrong dispatch input')
    assert hosted.dispatch(env, event) == sha
    print('dispatch fields: missing, rerun, selector and SHA refusals, restored binding')


def source_controls(root: Path) -> None:
    head = git('rev-parse', 'HEAD')
    tree = git('rev-parse', head + '^{tree}')
    values = git('rev-parse', *(head + ':' + path for path in work.PINS)).splitlines()
    actual = dict(zip(work.PINS, values, strict=True))
    entries = work.manifest(head)

    def check(**changes: object) -> None:
        args = dict(expected=head, head=head, tree=tree, status='', pins=actual)
        work.compare_source(**(args | changes))

    def denied(reason: str, call: Callable, *args: object, **kwargs: object) -> None:
        try:
            call(*args, **kwargs)
        except ValueError as error:
            assert error.args == (reason,)
        else:
            raise AssertionError('admitted ' + reason)

    stale = dict(zip(work.PINS, (
        '84baebb6e47264ced9b56adcb3e0937f68b2e795', '3b5dc1e65e981bc2b3b67826fdc0ea91222fb449',
        'aab2fee77517b7b40c858bf5ff016d00f44e5cdf', '4d69d13dc2bee89339d2bab0c4fd343614e6b859')))
    denied('runtime', check, pins=actual | stale)
    check()
    for path in actual:
        denied(path, check, pins=actual | {path: '0'*40})
        check()
    denied('head', check, head='0'*40)
    denied('tree', check, head=work.BASE, expected=work.BASE, tree='0'*40)
    denied('dirty', check, status=' M file')
    denied('pin set', check, pins=actual | {'foreign': head})
    denied('pin set', check, pins={k: v for k, v in actual.items() if k != 'cli'})
    check()
    for path in (b'tests/integration/fake_claude.sh', b'tests/conftest.py', b'tests/integration/conftest.py',
                 b'uv.lock', b'web/package-lock.json', b'.github/workflows/attachment-focused-qa.yml'):
        assert path in entries
        check()
        denied('outside support', work.delta, entries | {path: entries[b'AGENTS.md']}, head != work.BASE)
        work.delta(entries, head != work.BASE)
    for name in work.SUPPORT:
        denied('support path or mode', work.delta, entries | {name.encode(): b'100755 blob ' + b'0'*40},
               head != work.BASE)

    # A real nested tree change couples the two OIDs, unlike the independent comparison above.
    fixture = root / 'objects'
    fixture.mkdir()

    def obj(*args: str, data: bytes = b'') -> str:
        return subprocess.check_output(['git', *args], input=data, cwd=fixture, timeout=5).decode().strip()

    obj('init', '--quiet', '--bare')

    def nested(body: bytes) -> tuple:
        leaf = obj('hash-object', '-w', '--stdin', data=body)
        bundled = obj('mktree', data=f'100644 blob {leaf}\tSKILL.md\n'.encode())
        skills = obj('mktree', data=f'040000 tree {bundled}\tbundled\n'.encode())
        runtime = obj('mktree', data=f'040000 tree {skills}\tskills\n'.encode())
        return runtime, bundled

    original = nested(b'approved')
    changed = nested(b'changed')
    assert all(a != b for a, b in zip(original, changed, strict=True))
    assert nested(b'approved') == original
    # Two actual commits in a private object database. Only the fake blob changes.
    def commit(payload: bytes) -> str:
        blob = obj('hash-object', '-w', '--stdin', data=payload)
        tree = obj('mktree', data=f'{entries[fake].split()[0].decode()} blob {blob}\tfake_claude.sh\n'.encode())
        return obj('-c', 'user.name=Control', '-c', 'user.email=control@example.invalid',
                   'commit-tree', tree, '-m', 'synthetic')
    fake = b'tests/integration/fake_claude.sh'
    body = Path(fake.decode()).read_bytes()
    for data in (body, body+b'# drift\n', body):
        row = obj('ls-tree', commit(data)).split('\t')[0].encode()
        candidate = entries | {fake: row}
        check()
        if data == body:
            work.delta(candidate, head != work.BASE)
        else:
            denied('outside support', work.delta, candidate, head != work.BASE)
    sql = ast.parse(Path('runtime/identities/schema.py').read_bytes())
    literals = {node.targets[0].id: ast.literal_eval(node.value).encode() for node in sql.body
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in ('NAMING_DDL', 'REFERENCE_DDL')}
    copies = [Path(path).read_bytes() for path in actual if path.endswith('.sql')]
    assert len(literals) == len(copies) == 2
    for raw in [*literals.values(), *copies]:
        assert len(raw) == 1646 and digest(raw) == '9b195182d835f50d527b52afe362312ee6c56f533d18c72a5de435394b98d75e'
    print('source: stale and eight independent pins, nested trees, dirty/head/tree, path, mode, SQL controls')

    asset = work.read(work.PENDING)
    for invalid in (asset[:-1], asset+b'x', asset[:100]+bytes([asset[100] ^ 1])+asset[101:]):
        try:
            work.pending_files(invalid)
        except AssertionError:
            continue
        raise AssertionError('changed pending input')
    for name, snapshot in work.workflow_inputs().items():
        rows = work.restore_history(root / name, name, snapshot)
        assert len(rows['workflow_seq_definitions']) == 3
        print(name, work.WORKFLOW_INPUTS[name][2], 'rows in 175 original tables')
    previous = None
    for name, (meta, files) in work.pending_files(asset).items():
        rows = work.restore_pending(root / name, name, meta, files)
        if previous:
            for key in ('audit_log', 'workflow_publication_journals'):
                assert rows[key][:len(previous[key])] == previous[key]
            assert {k for k in rows if work.frame(rows[k]) != work.frame(previous[k])} == {
                'identity_name_owners', 'identity_name_claims', 'sqlite_sequence', 'audit_log',
                'workflow_publication_journals', 'workflow_authority_pointers'}
        previous = rows
        print(name, meta['rows'], 'rows, generation', meta['generation'])


def interpreter_controls(root: Path) -> None:
    # Exercise only the pinned parent's offline interpreter probe, never main/pytest.
    probe = runpy.run_path('tests/helpers/integration_parent.py')['verify_interpreter_binding']
    sha = git('rev-parse', 'HEAD')
    python = Path(sys.executable)
    env = dict(HOME=str(root), TMPDIR=str(root), UV_CACHE_DIR=str(root / 'cache'),
               UV_NO_SYNC='1', UV_NO_CONFIG='1', UV_OFFLINE='1', UV_PYTHON_DOWNLOADS='never',
               UV_PYTHON=str(python))
    with redirect_stdout(StringIO()) as output:
        probe(env, python, Path(shutil.which('uv')), root, sha)
    raw = output.getvalue().encode()
    observation = json.loads(raw)
    before = b'uv output\n{"kind":"other"}\n'
    after = b'1 passed\n'
    reordered = json.dumps(dict(reversed(observation.items()))).encode() + b'\n'
    for line in (raw, reordered):
        assert interpreter_digest(before + line + after, root, sha) == digest(python.read_bytes())

    invalid = {
        'missing': b'',
        'duplicate': raw + raw,
        'malformed': raw + raw.rstrip()[:-1],
        'duplicate-key': raw.replace(b'{', b'{"kind":"other",', 1),
        'missing-binding': encoded({k: v for k, v in observation.items() if k != 'binding'}),
        'extra-field': encoded(dict(observation, extra=True)),
        'kind': encoded(dict(observation, kind='other')),
        'source': encoded(dict(observation, source='/other')),
        'revision': encoded(dict(observation, revision='0' * 40)),
    }
    binding = observation['binding']
    for key, value in [('executable', '/other/python'), ('sha256', '0' * 64), ('prefix', '/other'),
                       ('version', [*binding['version'][:2], binding['version'][2] + 1])]:
        invalid[key] = encoded(dict(observation, binding={**binding, key: value}))
    for name, data in invalid.items():
        try:
            interpreter_digest(before + data + b'\n' + after, root, sha)
        except ValueError:
            continue
        raise AssertionError(f'accepted invalid parent observation: {name}')
    print('interpreter: sorted and reordered accepted, rejected', *invalid)



def archive_controls(op: Resources) -> None:
    import zipfile
    out = hosted.destination()
    started = int(time.time()) - 2
    admission = dict(run=1, job=2, runner=3, group='GitHub Actions', labels=['ubuntu-24.04'],
        attempt=1, started=started, deadline=started+1620, sha=op.sha, tree=op.tree, branch='task/control',
        workflow=hosted.WORKFLOW, workflow_id=4, workflow_digest=digest(Path(hosted.WORKFLOW).read_bytes()),
        selection='identity-rename')
    (out / 'admission.json').write_bytes(encoded(admission))
    data = b'x'*12079
    (out / 'local.go').write_bytes(data)
    op.record.update(engine='28.0.4',driver=digest(data),driver_bytes=len(data),
                     prework_seconds=780,deadline=admission['deadline'])
    for stage in op.record['stages'].values():
        stage.update(started=started,finished=started+1)
    op.persist()
    path = op.root / 'test.zip'
    with zipfile.ZipFile(path, 'x') as bundle:
        for item in out.rglob('*'):
            if item.is_file():
                bundle.write(item, str(item.relative_to(out)))
    meta = dict(id=1,name='identity-rename-1-1',expired=False,workflow_run=dict(id=1,head_sha=op.sha),
                size_in_bytes=path.stat().st_size,digest='sha256:'+digest(path.read_bytes()))
    with patch.object(hosted,'DRIVER_SHA256',digest(data)):
        reject(hosted.archive,path,dict(meta,digest='sha256:'+'0'*64),op.sha,1)
        assert hosted.archive(path,meta,op.sha,1) == 19
        wrong = data[:-1]+b'y'
        (out/'local.go').write_bytes(wrong)
        (out/'operation.json').write_bytes(encoded(dict(op.record,driver=digest(wrong))))
        reject(hosted.downloaded,out,op.sha,1)
        (out/'local.go').write_bytes(data)
        reject(hosted.downloaded,out,op.sha,1)
        for change in (dict(waits=[]), dict(storage={}), dict(removed=op.record['removed'][:-1]),
                       dict(events=[e for e in op.record['events'] if e[1] != 'absent-id'])):
            (out/'operation.json').write_bytes(encoded(op.record | change))
            reject(hosted.downloaded,out,op.sha,1)
        op.persist()
        assert hosted.downloaded(out,op.sha,1) == 19
    print('archive hash, recomputed altered driver, receipt, waits, storage, removals, ID absence, restored failed prefix')


def ambiguous_create(root: Path) -> None:
    case = root / 'ambiguous'
    case.mkdir()
    os.environ['RUNNER_TEMP'] = str(case)
    hosted.destination().mkdir()
    class Lost(hosted.Operation):
        def docker(self, *args, **options):
            if args[:2] == ('container','ls'):
                if '--no-trunc' not in args:
                    return ''
                return '1'*64+'\n'+'2'*64
            assert args[0] == 'create'
            (case / 'retained').touch(exist_ok=False)
            raise TimeoutError
    op = Lost(dict(sha=git('rev-parse','HEAD'), tree=git('rev-parse','HEAD^{tree}'),
                   run=1,deadline=int(time.time())+200))
    reject(op.launch, 'holder', 'exit 0', 5)
    op.finish(124)
    assert op.record['status'] == 124 and not op.ids and not op.record['removed']
    assert op.record['uncertain'] == [op.tag+'-holder'] and (case/'retained').exists()
    print('lost create, ambiguous listing, no ID adoption or removal')


def controls() -> None:
    if not __debug__:
        raise SystemExit(125)
    original = os.environ.get('RUNNER_TEMP')
    with tempfile.TemporaryDirectory() as scratch:
        dispatch_controls()
        driver_controls()
        prefixes()
        interfaces(Path(scratch))
        source_controls(Path(scratch))
        interpreter_controls(Path(scratch))
        try:
            ambiguous_create(Path(scratch))
            for case, fault, code in [('uncertain', 'stop', 0), ('altered', 'digest', 0),
                                      ('raw mismatch', 'raw', 19), ('combined', 'digest', 19), ('absence', 'listing', 19), ('partial', '', 19)]:
                root = Path(scratch) / case
                root.mkdir()
                os.environ['RUNNER_TEMP'] = str(root)
                hosted.destination().mkdir()
                status = subprocess.run([sys.executable, '-I', '-c', f'raise SystemExit({code})'],
                                        timeout=5).returncode
                assert status == code
                op = Resources(root, fault, status)
                try:
                    op.finish(status)
                except (AssertionError, OSError) as error:
                    op.fail(125, type(error).__name__)
                receipt = json.loads((hosted.destination() / 'operation.json').read_bytes())
                assert receipt['status'] == (code or 125)
                assert [entry[1] for entry in receipt['errors']] == ([19] if code else []) + ([125] if fault else [])
                retained = {p.name for p in root.iterdir() if p.is_file()}
                if fault:
                    expected = {*op.ids.values(), *op.volumes.values()}
                    if fault == 'listing':
                        expected.remove(op.ids['init'])
                    assert retained == expected and op.running and not receipt['removed']
                    assert op.copied == (fault != 'stop')
                    assert ('inventory' in receipt) == (fault == 'listing')
                else:
                    assert not retained and receipt['phase'] == 'disposed' and len(receipt['removed']) == 6
                    assert set(receipt['inventory']) == set(op.files)
                    archive_controls(op)
                print(case, receipt['phase'], receipt['status'], len(retained))
        finally:
            if original is None:
                os.environ.pop('RUNNER_TEMP', None)
            else:
                os.environ['RUNNER_TEMP'] = original


if __name__ == '__main__':
    controls()
