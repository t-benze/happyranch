"""Single hosted support operation. Only the outer admission reads Actions metadata."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import signal
import resource
import tempfile
import subprocess
import sys
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

from work import BASE, NODES, clean, digest, encoded, git, read, unique, verify

IMAGE = 'node@sha256:107ceb6ad85808049dccef12414bf17b08eceb299eaf755c0339dc5fc8958d6b'
WORKFLOW = '.github/workflows/attachment-focused-qa.yml'
REPO = 't-benze/happyranch'
JOB = 'Identity rename v1'
MIB = 1024**2
ENV = os.environ
FILES = {'result.json', 'evidence-sentinel', *(n + ext for n in NODES for ext in ('.xml', '.json'))}


def dispatch(env: dict, event: dict) -> str:
    sha = env['EXPECTED_SHA']
    assert re.fullmatch('[a-f0-9]{40}', sha) and sha != BASE
    assert sha == env['GITHUB_SHA'] == env['GITHUB_WORKFLOW_SHA']
    assert env['GITHUB_REPOSITORY'] == REPO and env['GITHUB_EVENT_NAME'] == 'workflow_dispatch'
    assert env['GITHUB_RUN_ATTEMPT'] == '1' and env['GITHUB_REF_TYPE'] == 'branch'
    assert env['GITHUB_REF_NAME'] and env['GITHUB_REF'] == 'refs/heads/' + env['GITHUB_REF_NAME']
    assert env['GITHUB_WORKFLOW_REF'] == REPO + '/' + WORKFLOW + '@' + env['GITHUB_REF']
    assert env['RUNNER_ENVIRONMENT'] == 'github-hosted' and env['RUNNER_ARCH'] == 'X64'
    assert env['RUNNER_OS'] == 'Linux' and env['RUNNER_NAME']
    assert event['inputs']['selection'] == 'identity-rename' and event['inputs']['expected_sha'] == sha
    assert event['repository']['full_name'] == REPO and event['ref'] == env['GITHUB_REF']
    return sha


def admission() -> None:
    event = json.loads(Path(ENV['GITHUB_EVENT_PATH']).read_bytes(), object_pairs_hook=unique)
    sha = dispatch(ENV, event)
    assert 'VERSION_ID="24.04"' in Path('/etc/os-release').read_text()
    assert git('rev-list', '--count', sha) == '1' and git('rev-parse', '--is-shallow-repository') == 'true'
    assert not git('ls-files', '--others', '--ignored', '--exclude-standard')
    tree = clean(sha)
    run = int(ENV['GITHUB_RUN_ID'])

    def get(path: str) -> dict:
        request = Request('https://api.github.com/repos/' + REPO + path,
                          headers={'Authorization': 'Bearer ' + ENV['GH_TOKEN']})
        with urlopen(request, timeout=10) as response:
            return json.load(response, object_pairs_hook=unique)

    branch = ENV['GITHUB_REF_NAME']
    assert get('/branches/' + quote(branch, safe=''))['commit']['sha'] == sha
    path = '/actions/runs/' + str(run)
    meta = get(path)
    assert type(run) is int and run > 0 and meta['repository']['full_name'] == REPO
    assert type(meta['workflow_id']) is int and meta['workflow_id'] > 0
    assert type(meta['run_attempt']) is int and type(meta['id']) is int
    assert meta['event'] == 'workflow_dispatch' and meta['path'] == WORKFLOW and meta['run_attempt'] == 1
    assert meta['id'] == run and meta['head_branch'] == branch and meta['head_sha'] == sha
    jobs = get(path + '/attempts/1/jobs?per_page=100')
    assert jobs['total_count'] == len(jobs['jobs']) >= 3
    assert len({j['id'] for j in jobs['jobs']}) == len(jobs['jobs'])
    for item in jobs['jobs']:
        assert item['run_id'] == run and item['head_sha'] == sha and item['run_attempt'] == 1
        assert type(item['id']) is int and item['id'] > 0 and type(item['run_attempt']) is int
        if item['conclusion'] == 'skipped':
            assert item['status'] == 'completed' and item['name'] != JOB
    job, = [j for j in jobs['jobs'] if j['conclusion'] != 'skipped']
    assert job['conclusion'] is None and type(job['runner_id']) is int
    assert job['name'] == JOB and job['run_id'] == run and job['head_sha'] == sha
    assert job['status'] == 'in_progress' and job['runner_name'] == ENV['RUNNER_NAME']
    assert job['runner_group_name'] == 'GitHub Actions' and job['runner_id'] > 0 and job['id'] > 0
    assert job['labels'] == ['ubuntu-24.04']
    started = int(datetime.fromisoformat(job['started_at']).timestamp())
    assert 0 <= time.time() - started < 1620
    assert get('/branches/' + quote(branch, safe=''))['commit']['sha'] == sha
    assert clean(sha) == tree
    out = destination()
    out.mkdir(mode=0o700)
    (out / 'admission.json').write_bytes(encoded(dict(
        run=run, job=job['id'], runner=job['runner_id'], group=job['runner_group_name'],
        labels=job['labels'], attempt=1, started=started, deadline=started + 1620,
        sha=sha, tree=tree, branch=branch, workflow=WORKFLOW, workflow_id=meta['workflow_id'],
        workflow_digest=digest(Path(WORKFLOW).read_bytes()), selection='identity-rename')))


def destination() -> Path:
    return Path(ENV['RUNNER_TEMP']) / 'identity-rename'


# All scripts travel as literal arguments. Only named tmpfs volumes are mounted.
BOUNDARY = """
set -euo pipefail
test "$(cat /sys/fs/cgroup/memory.max)" = "$1"
test "$(cat /sys/fs/cgroup/memory.swap.max)" = 0
test "$(cat /sys/fs/cgroup/pids.max)" = "$2"
test "$(cat /sys/fs/cgroup/cpu.max)" = "$3 100000"
test "$(id -u):$(id -g)" = 1000:1000
test "$(node -v)" = v24.19.0
grep -Eq '^Seccomp:[[:space:]]+2$' /proc/self/status
grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/self/status
grep -Eq '^CapEff:[[:space:]]+0+$' /proc/self/status
node -e '
const fs=require("fs")
for (const [p,mb,n] of [["/scratch",4096,200000],["/evidence",192,10000]]) {
 const v=fs.statfsSync(p)
 if(v.type!==0x1021994 || v.bsize*v.blocks!==mb*1048576 || v.files!==n) process.exit(90)
}'
"""
INIT = """
mkdir /scratch/{home,tmp,source}
cd /scratch/source
git init -q
git index-pack --stdin >/dev/null
echo "$4" > .git/shallow
git checkout -q --detach "$4"
test "$(git rev-parse HEAD)" = "$4"
printf %s "$4" > /scratch/source-sentinel
printf %s "$4" > /evidence/evidence-sentinel
"""
COMMON = """
test "$(cat /scratch/source-sentinel)" = "$4"
test "$(cat /evidence/evidence-sentinel)" = "$4"
export HOME=/scratch/home TMPDIR=/tmp UV_CACHE_DIR=/scratch/cache UV_PYTHON_INSTALL_DIR=/scratch/python
export PATH=/scratch:/usr/local/bin:/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
cd /source
test "$(git rev-parse HEAD)" = "$4"
test -z "$(git status --porcelain)"
"""
SETUP = """
cat > /scratch/uv
chmod 700 /scratch/uv
test "$(sha256sum /scratch/uv | cut -d' ' -f1)" = "$5"
uv python install 3.14
uv sync --frozen --python 3.14
(cd web && npm ci && npm run build)
test -s web/dist/index.html
test -z "$(git status --porcelain)"
sha256sum uv.lock web/package-lock.json web/dist/index.html .venv/bin/python /usr/local/bin/node
"""
WORK = """
ulimit -f 8192
export UV_NO_SYNC=1 UV_OFFLINE=1 UV_NO_CONFIG=1 UV_PYTHON_DOWNLOADS=never
export UV_PROJECT_ENVIRONMENT=/source/.venv UV_PYTHON=/source/.venv/bin/python
export HAPPYRANCH_TEST_REAL_PLATFORM=1
exec /source/.venv/bin/python tests/helpers/identity_rename/work.py "$4"
"""
INVENTORY = """
const f=require('fs'), crypto=require('crypto')
if (f.readFileSync('/scratch/source-sentinel','ascii')!==process.argv[1]) process.exit(89)
const items={}
for (const name of f.readdirSync('/evidence')) {
 if(!JSON.parse(process.argv[2]).includes(name)) process.exit(90)
 const p='/evidence/'+name, s=f.lstatSync(p)
 if(!s.isFile() || s.nlink!==1 || s.uid!==1000 || !s.size || s.size>65536) process.exit(91)
 items[name]=[s.size,crypto.createHash('sha256').update(f.readFileSync(p)).digest('hex')]
}
console.log(JSON.stringify(items))
"""
SPACE = """
const fs=require('fs')
const stats=['/scratch','/evidence'].map(p=>{
 const s=fs.statfsSync(p)
 return [s.bavail*s.bsize,s.ffree]
})
console.log(JSON.stringify(stats))
"""


def authenticate(files: dict[str, bytes], inventory: dict, sha: str, code: int, tree: str) -> None:
    assert set(files) <= FILES and inventory == {k: [len(v), digest(v)] for k, v in files.items()}
    verify(files, sha, code, tree)


def command(args: list[str], seconds: float, data: bytes | None = None, cap: int = 65536) -> bytes:
    if seconds <= 0:
        raise TimeoutError
    # Never pipe raw output to Actions. Limit the file at the writer as well as
    # checking its final size (the extra byte distinguishes exact fit).
    def bound() -> None:
        resource.setrlimit(resource.RLIMIT_FSIZE, (cap + 1, cap + 1))

    with tempfile.TemporaryFile() as log, subprocess.Popen(
            args, stdin=subprocess.PIPE if data else subprocess.DEVNULL, stdout=log, stderr=subprocess.DEVNULL,
            start_new_session=True, preexec_fn=bound) as proc:
        try:
            proc.communicate(data, timeout=seconds)
            if proc.returncode:
                raise subprocess.CalledProcessError(proc.returncode, [args[0]])
            assert log.tell() <= cap
            log.seek(0)
            return log.read()
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


class Operation:
    def __init__(self, admission: dict) -> None:
        self.sha = admission['sha']
        self.tree = admission['tree']
        self.deadline = admission['deadline']
        self.limit = self.deadline - 120
        self.tag = f"rename-{admission['run']}-1"
        self.volumes = {k: self.tag + '-' + k for k in ('scratch', 'evidence')}
        self.ids = {}
        self.record = dict(image=IMAGE, sha=self.sha, deadline=self.deadline, volumes=self.volumes,
                           containers=self.ids, stages={}, removed=[], errors=[], status=0)
        self.phase = 'acquisition'
        self.persist()

    def persist(self) -> None:
        self.record['phase'] = self.phase
        self.record['observed'] = time.time()
        (destination() / 'operation.json').write_bytes(encoded(self.record))

    def fail(self, code: int, reason: str) -> None:
        self.record['status'] = self.record['status'] or code
        self.record['unverified_absence'] = [c for c in [*self.ids.values(), *self.volumes.values()]
                                              if c not in self.record['removed']]
        self.record['errors'].append([self.phase, code, reason])
        self.persist()

    def docker(self, *args: str, timeout: int = 5, data: bytes | None = None, cap: int = 65536) -> str:
        return command(['docker', *args], min(timeout, self.limit-time.time()), data, cap).decode().strip()

    def absent(self, kind: str, name: str) -> None:
        flags = ['-aq'] if kind == 'container' else ['-q']
        assert not self.docker(kind, 'ls', *flags, '--filter', f'name=^/?{name}$')

    def acquire(self) -> None:
        assert clean(self.sha) == self.tree
        version = self.docker('version', '--format', '{{.Server.Version}}')
        assert re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) and int(version.split('.')[0]) >= 26
        info = json.loads(self.docker('info', '--format', '{{json .}}', cap=MIB))
        assert info['CgroupVersion'] == '2' and 'local' in info['Plugins']['Volume']
        assert info['MemoryLimit'] and info['PidsLimit'] and info['NCPU'] >= 2
        assert info['MemTotal'] >= 8192 * MIB and shutil.disk_usage('.').free >= 3 * 1024 * MIB
        driver = command(['curl', '-fsS', '--max-time', '9',
                          f'https://raw.githubusercontent.com/moby/moby/v{version}/volume/local/local.go'], 10)
        assert b'package local' in driver
        (destination() / 'local.go').write_bytes(driver)
        self.record.update(engine=version, driver=digest(driver), ram=info['MemTotal'])
        self.docker('pull', IMAGE, timeout=120, cap=8*MIB)
        image, = json.loads(self.docker('image', 'inspect', IMAGE))
        assert image['Architecture'] == 'amd64' and image['Os'] == 'linux' and image['Size'] <= 2048*MIB
        assert not image['Config'].get('Volumes')
        self.record.update(image_id=image['Id'], image_bytes=image['Size'])
        for key, name in self.volumes.items():
            self.absent('volume', name)
            limits = 'size=4g,nr_inodes=200000' if key == 'scratch' else 'size=192m,nr_inodes=10000'
            options = limits + ',mode=1777'
            assert self.docker('volume', 'create', '--driver', 'local', '--label', 'owner=' + self.tag,
                               '--opt', 'type=tmpfs', '--opt', 'device=tmpfs', '--opt', 'o=' + options, name) == name
            volume, = json.loads(self.docker('volume', 'inspect', name))
            assert volume['Driver'] == 'local' and volume['Labels']['owner'] == self.tag
            assert volume['Options'] == dict(type='tmpfs', device='tmpfs', o=options)
            self.persist()

    def inspect(self, key: str) -> dict:
        cid = self.ids[key]
        item, = json.loads(self.docker('inspect', cid, cap=MIB))
        assert item['Id'] == cid and item['Name'] == '/' + self.tag + '-' + key
        assert item['Image'] == self.record['image_id'] and item['Config']['User'] == '1000:1000'
        mounts = item['Mounts']
        assert all(m['Type'] == 'volume' and m['RW'] for m in mounts)
        expected = {'/scratch': self.volumes['scratch'], '/evidence': self.volumes['evidence']}
        if key in ('prepare', 'work'):
            expected.update({'/source': self.volumes['scratch'], '/tmp': self.volumes['scratch']})
        assert len(mounts) == len(expected) and {m['Destination']:m['Name'] for m in mounts} == expected
        host = item['HostConfig']
        assert not host['Privileged'] and host['ReadonlyRootfs'] and not host['CapAdd']
        assert host['CapDrop'] == ['ALL'] and 'no-new-privileges' in host['SecurityOpt']
        assert host['NetworkMode'] == ('bridge' if key == 'prepare' else 'none')
        holder = key == 'holder'
        assert host['Memory'] == host['MemorySwap'] == (64 if holder else 3840)*MIB
        assert host['PidsLimit'] == (16 if holder else 496) and host['NanoCpus'] == (5 if holder else 195)*10**7
        assert host['ShmSize'] == 256*MIB and host['LogConfig'] == dict(
            Type='local', Config={'max-size':'64k' if holder else '2m', 'max-file':'1', 'compress':'false'})
        self.record['stages'][key].update(config=digest(encoded(host)), cpu=host['NanoCpus'],
            pids=host['PidsLimit'], memory=host['Memory'], network=host['NetworkMode'], log=host['LogConfig'])
        return item['State']

    def launch(self, key: str, script: str, seconds: int, data: bytes | None = None) -> int:
        self.phase = key
        stage_limit = self.limit
        self.limit = min(stage_limit, time.time() + seconds)
        name = self.tag + '-' + key
        self.absent('container', name)
        holder = key == 'holder'
        mem, cpu, pids = (64, 5000, 16) if holder else (3840, 195000, 496)
        args = ['create', '--init', '--name', name, '--user=1000:1000', '--read-only', '--cap-drop=ALL',
                '--security-opt=no-new-privileges', '--network=' + ('bridge' if key == 'prepare' else 'none'),
                '--cpus=' + str(cpu/100000), f'--memory={mem}m', f'--memory-swap={mem}m',
                f'--pids-limit={pids}', '--shm-size=256m', '--log-driver=local', '--log-opt=max-file=1',
                '--log-opt=compress=false', '--log-opt=max-size=' + ('64k' if holder else '2m')]
        if data:
            args.append('-i')
        for volume, name_on_disk in self.volumes.items():
            args.extend(['--mount', f'type=volume,src={name_on_disk},dst=/{volume},volume-nocopy'])
        if key in ('prepare', 'work'):
            for path in ('tmp', 'source'):
                args.extend(['--mount', f'type=volume,src={self.volumes["scratch"]},dst=/{path},volume-subpath={path},volume-nocopy'])
        args += [IMAGE, 'bash', '-c', BOUNDARY + script, key, str(mem*MIB), str(pids), str(cpu),
                 self.sha, self.record.get('uv', ''), str(self.deadline)]
        self.record['stages'][key] = stage = dict(name=name, started=time.time(), script=digest(encoded(args)))
        self.persist()
        cid = self.docker(*args)
        assert re.fullmatch('[a-f0-9]{64}', cid)
        self.ids[key] = cid
        self.persist()
        if holder:
            self.docker('start', cid)
            assert self.inspect(key)['Running']
            self.limit = stage_limit
            return 0
        output = ''
        try:
            output = self.docker('start', '-ai' if data else '-a', cid, timeout=seconds, data=data, cap=8*MIB)
            stage['output'] = digest(output.encode())
        except subprocess.CalledProcessError as error:
            self.fail(error.returncode, 'start or workload')
        self.limit = stage_limit
        state = self.stopped(key)
        if key == 'prepare' and state['ExitCode'] == 0:
            tools = output.splitlines()[-5:]
            assert [row.split()[1] for row in tools] == [
                'uv.lock', 'web/package-lock.json', 'web/dist/index.html', '.venv/bin/python', '/usr/local/bin/node']
            stage['tools'] = {row.split()[1]: row.split()[0] for row in tools}
            assert all(re.fullmatch('[0-9a-f]{64}', h) for h in stage['tools'].values())
            for path in ('uv.lock', 'web/package-lock.json'):
                assert digest(Path(path).read_bytes()) == stage['tools'][path]
        stage.update(finished=time.time(), code=state['ExitCode'], peak_error=state['OOMKilled'])
        assert stage['finished'] - stage['started'] <= seconds
        if state['ExitCode'] and not self.record['status']:
            self.fail(state['ExitCode'], 'nonzero workload')
        self.persist()
        return state['ExitCode']

    def stopped(self, key: str) -> dict:
        state = self.inspect(key)
        assert state['Status'] == 'exited' and not state['Running'] and state['Pid'] == 0
        assert not state['OOMKilled'] and not state['Error']
        self.record['stages'][key]['closed'] = dict(pid=state['Pid'], running=state['Running'],
                                                   exit=state['ExitCode'], oom=state['OOMKilled'])
        return state

    def space(self, key: str) -> None:
        stats = json.loads(self.docker('exec', self.ids['holder'], 'node', '-e', SPACE, timeout=10))
        self.record[key] = stats
        self.persist()
        if key != 'after':
            assert stats[0][0] >= (512 if key == 'prepared' else 2048)*MIB and stats[0][1] >= (12000 if key == 'prepared' else 65000)
            assert stats[1][0] >= 8*MIB and stats[1][1] >= 100

    def execute(self) -> None:
        self.limit = min(time.time()+120, self.deadline-120)
        self.acquire()
        assert time.time() < self.limit
        self.limit = self.deadline-120
        self.launch('holder', 'remaining=$(($6-$(date +%s)))\ntest "$remaining" -gt 0\nexec sleep "$remaining"', 5)
        self.space('initial')
        # Feed only immutable Git objects from a depth-one checkout, no mounts,
        # working-tree state, host configuration or persisted checkout credentials.
        assert git('rev-list', '--count', 'HEAD') == '1'
        pack = command(['git', 'pack-objects', '--stdout', '--revs'], 30, (self.sha+'\n').encode(), 512*MIB)
        assert not self.launch('init', INIT, 60, pack) and not self.record['status']
        self.space('initialized')
        uv = Path(shutil.which('uv')).read_bytes()
        self.record['uv'] = digest(uv)
        assert not self.launch('prepare', COMMON + SETUP, 600, uv) and not self.record['status']
        self.space('prepared')
        self.record['prework_seconds'] = self.limit-time.time()
        self.persist()
        assert self.record['prework_seconds'] >= 780
        code = self.launch('work', COMMON + WORK, 780)
        self.finish(code)

    def finish(self, code: int) -> None:
        self.phase = 'closure'
        self.limit = self.deadline
        for key in ('init', 'prepare', 'work'):
            assert self.stopped(key)['ExitCode'] == self.record['stages'][key]['code']
        self.phase = 'export'
        self.space('after')
        self.export(code)
        self.dispose()

    def export(self, code: int) -> None:
        assert self.inspect('holder')['Running']

        def inventory() -> dict:
            return json.loads(self.docker('exec', self.ids['holder'], 'node', '-e', INVENTORY,
                                          self.sha, json.dumps(sorted(FILES)), timeout=10))
        items = inventory()
        assert set(items) <= FILES
        files = {name: self.docker('exec', self.ids['holder'], 'cat', '/evidence/' + name).encode() for name in items}
        authenticate(files, items, self.sha, code, self.tree)
        if not code:
            assert json.loads(files['result.json'])['stages'][0]['python'] == self.record['stages']['prepare']['tools']['.venv/bin/python']
        assert inventory() == items
        out = destination() / 'verified'
        out.mkdir()
        for name, raw in files.items():
            (out / name).write_bytes(raw)
        authenticate({p.name:read(p) for p in out.iterdir()}, items, self.sha, code, self.tree)
        self.record['inventory'] = items
        self.persist()

    def dispose(self) -> None:
        self.phase = 'dispose'
        for key in ('init', 'prepare', 'work', 'holder'):
            cid = self.ids[key]
            if key == 'holder':
                assert self.docker('stop', '--time=2', cid) == cid
            self.stopped(key)
            assert self.docker('rm', cid) == cid
            self.absent('container', self.tag + '-' + key)
            self.record['removed'].append(cid)
            self.persist()
        for name in self.volumes.values():
            volume, = json.loads(self.docker('volume', 'inspect', name))
            assert volume['Labels']['owner'] == self.tag
            assert self.docker('volume', 'rm', name) == name
            self.absent('volume', name)
            self.record['removed'].append(name)
            self.persist()
        assert clean(self.sha) == self.tree
        self.record['unverified_absence'] = []
        self.phase = 'disposed'
        self.persist()


def downloaded(out: Path, sha: str, run: int) -> None:
    tree = clean(sha)
    assert out.resolve(strict=True) == out and re.fullmatch('[0-9a-f]{40}', sha)
    assert {p.name for p in out.iterdir()} == {'verified', 'admission.json', 'operation.json', 'local.go'}
    assert not (out / 'verified').is_symlink()
    admission = json.loads(read(out / 'admission.json'))
    result = json.loads(read(out / 'operation.json'))
    assert admission['sha'] == result['sha'] == sha and admission['tree'] == tree
    assert admission['workflow_digest'] == digest(Path(WORKFLOW).read_bytes())
    assert admission['run'] == run and admission['attempt'] == 1 and admission['selection'] == 'identity-rename'
    assert admission['started'] + 1620 == admission['deadline'] == result['deadline'] >= result['observed']
    assert result['phase'] == 'disposed' and result['status'] == 0 and not result['errors']
    assert result['image'] == IMAGE and result['driver'] == digest(read(out / 'local.go'))
    assert result['prework_seconds'] >= 780 and not result['unverified_absence']
    assert set(result['containers']) == set(result['stages']) == {'holder', 'init', 'prepare', 'work'}
    assert set(result['volumes']) == {'scratch', 'evidence'}
    removed = [*result['containers'].values(), *result['volumes'].values()]
    assert len(set(removed)) == len(result['removed']) == 6 and sorted(removed) == sorted(result['removed'])
    for key, seconds in [('init', 60), ('prepare', 600), ('work', 780)]:
        stage = result['stages'][key]
        assert stage['closed'] == dict(pid=0, running=False, exit=0, oom=False)
        assert 0 < stage['finished'] - stage['started'] <= seconds
    files = {p.name:read(p) for p in (out / 'verified').iterdir()}
    authenticate(files, result['inventory'], sha, 0, tree)


def main() -> int:
    assert 'GH_TOKEN' not in ENV
    out = destination()
    op = Operation(json.loads(read(out / 'admission.json')))
    def interrupt(signum: int, frame: object) -> None:
        raise InterruptedError
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    try:
        op.execute()
    except Exception as error:
        op.fail(125, type(error).__name__)
    files = list(out.rglob('*'))
    assert len(files) <= 14000 and sum(len(read(p)) for p in files if p.is_file()) <= 256*MIB
    if time.time() > op.deadline:
        op.fail(124, 'deadline')
    return op.record['status']


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit(125)
    if sys.argv[1:] == ['admit']:
        admission()
    elif sys.argv[1:2] == ['verify']:
        folder, commit, number = sys.argv[2:]
        downloaded(Path(folder), commit, int(number))
    elif not sys.argv[1:]:
        sys.exit(main())
    else:
        raise SystemExit(2)
