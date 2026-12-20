"""Finite interpreter and disposal controls. File stand-ins cannot certify Docker teardown."""
from __future__ import annotations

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
