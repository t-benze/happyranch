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
            self.ids[key] = self.tag + '-' + key
            self.record['stages'][key] = dict(code=status if key == 'work' else 0)
        for name in [*self.ids.values(), *self.volumes.values()]:
            (root / name).touch(exist_ok=False)
        # An intentionally failed first stage and an explicitly missing reader.
        self.files = {'evidence-sentinel': self.sha.encode(), NODES[0]+'.xml': junit(NODES[0], status)}
        h = digest(b'control')
        stage = dict(node=MODULE+'::'+NODES[0], ordinal=1, exit=status, seconds=1, start=1,
                     pid=2, python=h, log_bytes=7, log_sha256=h, xml_sha256=h)
        self.files['result.json'] = encoded(dict(sha=self.sha, tree=self.tree, exit=status,
            closed=True, stages=[stage], missing=[NODES[1]]))
        if status:
            self.fail(status, 'control child')

    def inspect(self, key: str) -> dict:
        assert (self.root / self.ids[key]).is_file()
        running = (key == 'holder' and self.running) or (key == 'work' and self.fault == 'stop')
        return dict(Status='running' if running else 'exited', Running=running, Pid=int(running),
                    ExitCode=self.record['stages'][key]['code'], OOMKilled=False, Error='')

    def docker(self, *args: str, **kwargs: object) -> str:
        if args[0] == 'exec':
            assert self.running and args[1] == self.ids['holder']
            if args[2] == 'cat':
                self.copied = True
                name = Path(args[3]).name
                value = self.files[name].decode()
                return value + 'x' if self.fault == 'digest' and name == 'result.json' else value
            if args[4] == hosted.SPACE:
                return '[[1,1],[1,1]]'
            assert args[4] == hosted.INVENTORY
            return json.dumps({name: [len(raw), digest(raw)] for name, raw in self.files.items()})
        if args[0] == 'stop':
            assert args[-1] == self.ids['holder']
            self.running = False
            return args[-1]
        if args[:2] == ('volume', 'inspect'):
            return json.dumps([{'Labels': {'owner': self.tag}}])
        if args[1] == 'ls':
            if args[0] == 'container' and args[2] != '-aq':
                raise RuntimeError('absence listing excluded stopped containers')
            if self.fault == 'listing':
                raise OSError('injected listing failure')
            name = args[-1].removeprefix('name=^/?').removesuffix('$')
            return name if (self.root / name).exists() else ''
        assert args[0] == 'rm' or args[:2] == ('volume', 'rm')
        assert args[-1] in {*self.ids.values(), *self.volumes.values()}
        (self.root / args[-1]).unlink()
        return args[-1]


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


def controls() -> None:
    if not __debug__:
        raise SystemExit(125)
    original = os.environ.get('RUNNER_TEMP')
    with tempfile.TemporaryDirectory() as scratch:
        dispatch_controls()
        source_controls(Path(scratch))
        interpreter_controls(Path(scratch))
        try:
            for case, fault, code in [('uncertain', 'stop', 0), ('altered', 'digest', 0),
                                      ('combined', 'digest', 19), ('absence', 'listing', 19), ('partial', '', 19)]:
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
                print(case, receipt['phase'], receipt['status'], len(retained))
        finally:
            if original is None:
                os.environ.pop('RUNNER_TEMP', None)
            else:
                os.environ['RUNNER_TEMP'] = original


if __name__ == '__main__':
    controls()
