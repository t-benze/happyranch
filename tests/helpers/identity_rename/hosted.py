"""Single hosted support operation. Only the outer admission reads Actions metadata."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import secrets
import signal
import resource
import tempfile
import subprocess
import sys
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

from work import BASE, NODES, clean, digest, encoded, git, read, unique, verify, raw_case, receipt

IMAGE = 'node@sha256:107ceb6ad85808049dccef12414bf17b08eceb299eaf755c0339dc5fc8958d6b'
ENGINE = '28.0.4'
DRIVER_URL = ('https://raw.githubusercontent.com/moby/moby/'
              '6430e49a55babd9b8f4d08e70ecb2b68900770fe/volume/local/local.go')
DRIVER_SIZE = 12079
DRIVER_SHA256 = '593548632129d72b2fe94724355b5240ea071c040cce654e151455cd807f2bf8'
WORKFLOW = '.github/workflows/attachment-focused-qa.yml'
REPO = 't-benze/happyranch'
JOB = 'Identity rename v1'
MIB = 1024**2
ENV = os.environ
FILES = {'failure.json', 'result.json', 'evidence-sentinel', *(n + ext for n in NODES for ext in ('.xml', '.json'))}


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
PRESSURE = """
const fs=require("fs")
const read=name=>fs.readFileSync("/sys/fs/cgroup/"+name,"ascii").trim()
const field=(name,key)=>Number(read(name).split("\\n").find(x=>x.startsWith(key+" ")).split(" ")[1])
console.log(JSON.stringify([Number(read("memory.current")),Number(read("memory.peak")),
 field("memory.stat","file"),field("memory.stat","shmem"),field("memory.events","oom"),
 field("memory.events","oom_kill"),Number(read("pids.current")),Number(read("pids.peak")),
 field("cpu.stat","usage_usec"),fs.statfsSync("/dev/shm").bavail*fs.statfsSync("/dev/shm").bsize]))
"""


def pressure(values: list, holder: bool = False) -> None:
    current, peak, files, shared, oom, kills, pids, maximum, cpu, free = values
    assert all(type(n) is int and n >= 0 for n in values)
    assert 0 < current <= peak < (64 if holder else 3840)*MIB
    assert 0 < pids <= maximum <= (16 if holder else 496)
    assert cpu and not oom and not kills and 0 < free <= 256*MIB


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
test /source -ef /scratch/source
test /tmp -ef /scratch/tmp
test ! /source -ef /tmp
test ! -e /scratch/candidate-sentinel
test "$(stat -c %u /source)" = 1000
test "$(stat -c %u /tmp)" = 1000
test "$(cat /sys/fs/cgroup/memory.events | awk '$1=="oom_kill"{print $2}')" = 0
test -r /sys/fs/cgroup/memory.peak
test -r /sys/fs/cgroup/memory.stat
test -r /sys/fs/cgroup/cpu.stat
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
exec /source/.venv/bin/python tests/helpers/identity_rename/work.py "$4" "$7"
"""
INVENTORY = """
const f=require('fs'), crypto=require('crypto')
const source='/scratch/source-sentinel'
if (process.argv[3]==='empty') {
 if (f.readdirSync('/scratch').includes('source-sentinel') || f.readdirSync('/evidence').length) process.exit(89)
} else {
 const s=f.lstatSync(source)
 if(!s.isFile()||s.nlink!==1||s.uid!==1000||s.size!==40||f.readFileSync(source,'ascii')!==process.argv[1]) process.exit(89)
}
const items={}
function checked(p,s) {
 const fd=f.openSync(p,f.constants.O_NOFOLLOW|f.constants.O_RDONLY)
 const raw=f.readFileSync(fd)
 for (const t of [f.fstatSync(fd),f.lstatSync(p)]) {
   for (const k of ['dev','ino','mode','uid','nlink','size','ctimeMs','mtimeMs']) if(s[k]!==t[k]) process.exit(92)
 }
 f.closeSync(fd)
 if(raw.length!==s.size)process.exit(93)
 return raw
}
for (const name of f.readdirSync('/evidence')) {
 if(!JSON.parse(process.argv[2]).includes(name)) process.exit(90)
 const p='/evidence/'+name, s=f.lstatSync(p)
 if(!s.isFile() || s.nlink!==1 || s.uid!==1000 || !s.size || s.size>65536) process.exit(91)
 items[name]=[s.size,crypto.createHash('sha256').update(checked(p,s)).digest('hex')]
}
console.log(JSON.stringify(items))
"""
RAW_PREFIX = """
const f=require('fs'), root='/scratch/naming-tests'
const files=f.readdirSync(root).filter(p=>p.endsWith('.xml')).sort()
const waits=[]
for(const p of f.readdirSync(root+'/stages')) {
 if(!['01','02'].includes(p)||!f.lstatSync(root+'/stages/'+p).isDirectory())process.exit(91)
 if(f.readdirSync(root+'/stages/'+p).includes('wait.json')) waits.push(p)
}
console.log(JSON.stringify([files,waits.sort()]))
"""
READ = """
const f=require('fs'), p=process.argv[1], cap=Number(process.argv[2])
const identity=s=>[s.dev,s.ino,s.mode,s.uid,s.nlink,s.size,s.ctimeNs,s.mtimeNs].join()
const s=f.lstatSync(p,{bigint:true})
if(!s.isFile()||s.uid!=1000||s.nlink!=1||s.size<1||s.size>cap)process.exit(91)
const fd=f.openSync(p,f.constants.O_RDONLY|f.constants.O_NOFOLLOW)
const buf=Buffer.alloc(cap+1)
const n=f.readSync(fd,buf)
if(n!=s.size||identity(s)!==identity(f.fstatSync(fd,{bigint:true}))||
   identity(s)!==identity(f.lstatSync(p,{bigint:true})))process.exit(92)
f.closeSync(fd)
process.stdout.write(buf.subarray(0,n))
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
    assert set(files) <= FILES and all(0 < len(v) <= 65536 for v in files.values())
    assert encoded(inventory) == encoded({k: [len(v), digest(v)] for k, v in files.items()})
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


def check_driver(engine: str, raw: bytes, receipt: dict) -> None:
    if engine != ENGINE:
        raise ValueError('engine')
    if len(raw) != DRIVER_SIZE:
        raise ValueError('driver size')
    if digest(raw) != DRIVER_SHA256:
        raise ValueError('driver digest')
    if (receipt['driver'] != DRIVER_SHA256 or type(receipt['driver_bytes']) is not int
            or receipt['driver_bytes'] != DRIVER_SIZE):
        raise ValueError('driver receipt')


class Operation:
    def __init__(self, admission: dict) -> None:
        self.admission = admission
        self.sha = admission['sha']
        self.tree = admission['tree']
        self.deadline = admission['deadline']
        self.limit = self.deadline - 120
        self.tag = f"rename-{admission['run']}-1"
        self.owner = self.tag + '-' + secrets.token_hex(16)
        self.volumes = {k: self.tag + '-' + k for k in ('scratch', 'evidence')}
        self.ids = {}
        self.record = dict(image=IMAGE, sha=self.sha, deadline=self.deadline, volumes=self.volumes,
                           containers=self.ids, stages={}, removed=[], errors=[], status=0,
                           owner=self.owner, storage={}, events=[], uncertain=[])
        self.phase = 'acquisition'
        self.persist()

    def persist(self) -> None:
        self.record['phase'] = self.phase
        self.record['observed'] = time.time()
        data = encoded(self.record)
        assert len(data) <= 65536
        out = destination() / 'operation.json'
        with tempfile.NamedTemporaryFile(dir=out.parent.parent, delete=False) as stream:
            stream.write(data)
        os.replace(stream.name, out)

    def event(self, action: str, key: str) -> None:
        self.record['events'].append([time.monotonic_ns(), action, key])
        self.persist()

    def error(self, exc: Exception) -> None:
        if isinstance(exc, subprocess.CalledProcessError):
            raw = exc.returncode
            self.fail(raw if raw > 0 else 128 - raw, 'command exit ' + str(raw))
        elif isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
            self.fail(124, 'timeout')
        else:
            self.fail(125, type(exc).__name__)

    def fail(self, code: int, reason: str) -> None:
        self.record['status'] = self.record['status'] or code
        self.record['unverified_absence'] = [c for c in [*self.ids.values(), *self.volumes.values()]
                                              if c not in self.record['removed']]
        self.record['errors'].append([self.phase, code, reason])
        self.persist()

    def docker(self, *args: str, timeout: int = 5, data: bytes | None = None, cap: int = 65536) -> str:
        result = command(['docker', *args], min(timeout, self.limit-time.time()), data, cap).decode()
        return result.removesuffix('\n') if args[0] == 'version' else result.strip()

    def absent(self, kind: str, name: str) -> None:
        flags = ['-aq'] if kind == 'container' else ['-q']
        assert not self.docker(kind, 'ls', *flags, '--filter', f'name=^/?{name}$')
        self.event('absent', name)

    def volume(self, key: str) -> dict:
        name = self.volumes[key]
        volume, = json.loads(self.docker('volume', 'inspect', name), object_pairs_hook=unique)
        limits = 'size=4g,nr_inodes=200000' if key == 'scratch' else 'size=192m,nr_inodes=10000'
        options = dict(type='tmpfs', device='tmpfs', o=limits + ',mode=1777')
        assert volume['Name'] == name and volume['Driver'] == 'local'
        assert volume['Labels'] == {'owner': self.owner} and volume['Options'] == options
        assert volume['CreatedAt'] and volume['Scope'] == 'local'
        observed = dict(created=volume['CreatedAt'], options=options, name=name)
        assert self.record['storage'].get(key, observed) == observed
        return observed

    def acquire(self) -> None:
        assert clean(self.sha) == self.tree
        version = self.docker('version', '--format', '{{.Server.Version}}')
        self.record['engine'] = version if re.fullmatch('[0-9a-zA-Z.+_-]{1,64}', version) else 'invalid'
        self.persist()
        if version != ENGINE:
            raise ValueError('engine')
        info = json.loads(self.docker('info', '--format', '{{json .}}', cap=MIB))
        assert info['CgroupVersion'] == '2' and 'local' in info['Plugins']['Volume']
        assert info['MemoryLimit'] and info['PidsLimit'] and info['NCPU'] >= 2
        assert info['MemTotal'] >= 8192 * MIB and shutil.disk_usage('.').free >= 3 * 1024 * MIB
        driver = command(['curl', '-q', '-fsS', '--proto', '=https', '--max-time', '9', DRIVER_URL], 10)
        self.record.update(driver=digest(driver), driver_bytes=len(driver), ram=info['MemTotal'])
        self.persist()
        check_driver(version, driver, self.record)
        path = destination() / 'local.go'
        with path.open('xb') as stream:
            stream.write(driver)
        check_driver(version, read(path), self.record)
        self.event('pull', 'image')
        self.docker('pull', IMAGE, timeout=120, cap=8*MIB)
        image, = json.loads(self.docker('image', 'inspect', IMAGE))
        assert image['Architecture'] == 'amd64' and image['Os'] == 'linux' and image['Size'] <= 2048*MIB
        assert not image['Config'].get('Volumes')
        self.record.update(image_id=image['Id'], image_bytes=image['Size'])
        self.event('pulled', 'image')
        for key, name in self.volumes.items():
            self.absent('volume', name)
            limits = 'size=4g,nr_inodes=200000' if key == 'scratch' else 'size=192m,nr_inodes=10000'
            options = limits + ',mode=1777'
            self.record['uncertain'].append(name)
            self.record.setdefault('options', {})[key] = options
            self.event('volume-create', name)
            assert self.docker('volume', 'create', '--driver', 'local', '--label', 'owner=' + self.owner,
                               '--opt', 'type=tmpfs', '--opt', 'device=tmpfs', '--opt', 'o=' + options, name) == name
            self.record['storage'][key] = self.volume(key)
            self.record['uncertain'].remove(name)
            self.event('volume-owned', name)

    def inspect(self, key: str) -> dict:
        cid = self.ids[key]
        item, = json.loads(self.docker('inspect', cid, cap=MIB))
        assert item['Id'] == cid and item['Name'] == '/' + self.tag + '-' + key
        assert item['Image'] == self.record['image_id'] and item['Config']['User'] == '1000:1000'
        stage = self.record['stages'][key]
        assert item['Config']['Labels']['owner'] == self.owner
        assert digest(encoded(item['Config']['Cmd'])) == stage['command']
        mounts = item['Mounts']
        assert all(m['Type'] == 'volume' and m['RW'] for m in mounts)
        expected = {'/scratch': self.volumes['scratch'], '/evidence': self.volumes['evidence']}
        if key in ('prepare', 'work'):
            expected.update({'/source': self.volumes['scratch'], '/tmp': self.volumes['scratch']})
        assert len(mounts) == len(expected) and {m['Destination']:m['Name'] for m in mounts} == expected
        host = item['HostConfig']
        assert host['Init'] is True and len(host['Mounts']) == len(expected)
        for mount in host['Mounts']:
            target = mount['Target']
            assert mount['Source'] == expected[target] and mount['Type'] == 'volume'
            opts = mount['VolumeOptions']
            assert opts['NoCopy'] and opts.get('Subpath', '') == (target[1:] if target in ('/source', '/tmp') else '')
        assert stage.get('config', digest(encoded(host))) == digest(encoded(host))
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
        args = ['create', '--init', '--label', 'owner=' + self.owner, '--name', name, '--user=1000:1000', '--read-only', '--cap-drop=ALL',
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
        if key in ('init','prepare'):
            script += "\nnode -e '" + PRESSURE + "'\n"
        args += [IMAGE, 'bash', '-c', BOUNDARY + script, key, str(mem*MIB), str(pids), str(cpu),
                 self.sha, self.record.get('uv', ''), str(self.deadline)]
        if key == 'work':
            a = self.admission
            authority = dict(objective='qualification', run=a['run'], job=a['job'], attempt=a['attempt'],
                             source=self.sha,candidate=self.sha,source_tree=self.tree,candidate_tree=self.tree,
                             admission=digest(encoded(a)),tools=digest(encoded(self.record['stages']['prepare']['tools'])))
            args.append(encoded(authority).decode())
        self.record['stages'][key] = stage = dict(name=name, started=time.time(), script=digest(encoded(args)),
                                                  command=digest(encoded(args[args.index(IMAGE)+1:])))
        self.record['uncertain'].append(name)
        self.event('create', key)
        try:
            cid = self.docker(*args)
            assert re.fullmatch('[a-f0-9]{64}', cid)
        except Exception as exc:
            self.error(exc)
            cid = self.docker('container', 'ls', '-aq', '--no-trunc', '--filter', f'name=^/{name}$',
                              '--filter', 'label=owner=' + self.owner)
            assert re.fullmatch('[a-f0-9]{64}', cid)
        self.ids[key] = cid
        self.persist()
        state = self.inspect(key)
        assert state['Status'] == 'created' and not state['Running'] and state['Pid'] == 0
        self.record['uncertain'].remove(name)
        self.event('owned', key)
        if self.record['status']:
            raise RuntimeError('creation receipt lost')
        self.event('start', key)
        if holder:
            self.docker('start', cid)
            live = self.inspect(key)
            assert live['Running'] and live['Pid'] > 0
            stage['live'] = [live['Pid'], live['StartedAt']]
            self.event('mounted', key)
            self.limit = stage_limit
            return 0
        output = ''
        try:
            output = self.docker('start', '-ai' if data else '-a', cid, timeout=seconds, data=data, cap=8*MIB)
            stage['output'] = digest(output.encode())
        except subprocess.CalledProcessError as error:
            self.error(error)
        self.limit = stage_limit
        state = self.stopped(key)
        if state['ExitCode'] and not self.record['status']:
            self.fail(state['ExitCode'], 'workload')
        stage.update(finished=time.time(), code=state['ExitCode'], peak_error=state['OOMKilled'])
        self.event('exited', key)
        if not state['ExitCode']:
            lines = output.splitlines()
            stage['pressure'] = json.loads(lines.pop())
            pressure(stage['pressure'])
        if key == 'prepare' and state['ExitCode'] == 0:
            tools = lines[-5:]
            assert [row.split()[1] for row in tools] == [
                'uv.lock', 'web/package-lock.json', 'web/dist/index.html', '.venv/bin/python', '/usr/local/bin/node']
            stage['tools'] = {row.split()[1]: row.split()[0] for row in tools}
            assert all(re.fullmatch('[0-9a-f]{64}', h) for h in stage['tools'].values())
            for path in ('uv.lock', 'web/package-lock.json'):
                assert digest(Path(path).read_bytes()) == stage['tools'][path]
        assert stage['finished'] - stage['started'] <= seconds
        self.persist()
        return state['ExitCode']

    def stopped(self, key: str) -> dict:
        state = self.inspect(key)
        assert state['Status'] == 'exited' and not state['Running'] and state['Pid'] == 0
        assert not state['OOMKilled'] and not state['Error']
        if 'code' in self.record['stages'][key]:
            assert self.record['stages'][key]['code'] == state['ExitCode']
        self.record['stages'][key]['closed'] = dict(pid=state['Pid'], running=state['Running'],
                                                   exit=state['ExitCode'], oom=state['OOMKilled'])
        return state

    def space(self, key: str) -> None:
        self.holder()
        values = json.loads(self.docker('exec', self.ids['holder'], 'node', '-e', PRESSURE, timeout=10))
        self.record['stages']['holder'].setdefault('pressure', {})[key] = values
        pressure(values, holder=True)
        assert shutil.disk_usage('.').free >= 512*MIB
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
        self.record['pack'] = [len(pack), digest(pack)]
        assert not self.launch('init', INIT, 60, pack) and not self.record['status']
        self.space('initialized')
        uv = Path(shutil.which('uv')).read_bytes()
        self.record['uv'] = digest(uv)
        assert not self.launch('prepare', COMMON + SETUP, 600, uv) and not self.record['status']
        self.space('prepared')
        self.record['prework_seconds'] = self.limit-time.time()
        self.persist()
        assert self.record['prework_seconds'] >= 780
        self.launch('work', COMMON + WORK, 780)

    def holder(self) -> None:
        state = self.inspect('holder')
        assert state['Running'] and [state['Pid'], state['StartedAt']] == self.record['stages']['holder']['live']
        for key in self.volumes:
            assert self.volume(key) == self.record['storage'][key]

    def close_payloads(self) -> bool:
        certain = not self.record['uncertain']
        for key in ('init', 'prepare', 'work'):
            if key not in self.ids:
                continue
            try:
                state = self.inspect(key)
                stage = self.record['stages'][key]
                if state['Running']:
                    assert stage['name'] not in self.record['uncertain']
                    self.event('stop', key)
                    assert self.docker('stop', '--time=10', self.ids[key], timeout=15) == self.ids[key]
                if state['Status'] == 'created':
                    assert not state['Running'] and state['Pid'] == 0
                    stage['unstarted'] = True
                else:
                    stopped = self.stopped(key)
                    assert stage['code'] == stopped['ExitCode']
                self.event('closed', key)
            except Exception as exc:
                self.error(exc)
                certain = False
        return certain

    def finish(self, code: int) -> None:
        self.phase = 'closure'
        self.limit = self.deadline
        certain = self.close_payloads()
        if not certain:
            if 'holder' in self.ids:
                self.holder()
            if not self.record['status']:
                self.fail(125, 'uncertain closure')
            return
        assert not self.record['uncertain']
        if not self.ids and not self.record['storage']:
            assert self.record['status']
            return
        self.holder()
        assert clean(self.sha) == self.tree
        self.phase = 'export'
        self.space('after')
        self.export(code)
        self.dispose()

    def binary(self, path: str, cap: int) -> bytes:
        return command(['docker', 'exec', self.ids['holder'], 'node', '-e', READ, path, str(cap)],
                       min(10, self.limit-time.time()), cap=cap)

    def export(self, code: int) -> None:
        empty = 'init' not in self.ids or self.record['stages']['init'].get('unstarted', False)
        def inventory() -> dict:
            return json.loads(self.docker('exec', self.ids['holder'], 'node', '-e', INVENTORY,
                                          self.sha, json.dumps(sorted(FILES)), 'empty' if empty else 'initialized',
                                          timeout=10), object_pairs_hook=unique)
        items = inventory()
        assert set(items) <= FILES
        files = {name: self.binary('/evidence/' + name, 65536) for name in items}
        if 'work' not in self.ids or self.record['stages']['work'].get('unstarted'):
            assert self.record['status'] and files == ({} if empty else {'evidence-sentinel': self.sha.encode()})
            assert items == {k:[len(v),digest(v)] for k,v in files.items()}
            assert inventory() == items
            self.record['inventory'] = items
            self.holder()
            self.persist()
            return
        source = receipt(self.binary('/scratch/naming-tests/manifest.json', 65536))
        assert encoded(source) == encoded(items)
        authenticate(files, items, self.sha, code, self.tree)
        stages = receipt(files['result.json'])['stages']
        waits = [{k:s[k] for k in ('pid','start','exit')} for s in stages]
        if code:
            failure = receipt(files['failure.json'])
            if failure['phase'] == 'wait':
                waits.append(failure['attempt'])
        def prefix():
            return json.loads(self.docker('exec', self.ids['holder'], 'node', '-e', RAW_PREFIX))
        observed = prefix()
        assert observed == [sorted(n+'.xml' for n in NODES[:len(stages)]),
                            [f'{n+1:02d}' for n in range(len(waits))]]
        for i, wait in enumerate(waits, 1):
            directory = f'/scratch/naming-tests/stages/{i:02d}/'
            assert self.binary(directory+'wait.json', 65536) == encoded(wait)
            if i > len(stages):
                break
            node, stage = NODES[i-1], stages[i-1]
            log = self.binary(directory+'parent.log', MIB)
            assert [len(log), digest(log)] == [stage['log_bytes'], stage['log_sha256']]
            raw = self.binary('/scratch/naming-tests/' + node + '.xml', MIB)
            assert [len(raw), digest(raw)] == [stage['xml_bytes'], stage['xml_sha256']]
            assert raw_case(raw, node, stage['exit']) == stage['error']
            assert stage['python'] == self.record['stages']['prepare']['tools']['.venv/bin/python']
        assert inventory() == items and prefix() == observed
        self.holder()
        out = destination() / 'verified'
        with tempfile.TemporaryDirectory(dir=out.parent.parent) as staging:
            candidate = Path(staging) / 'verified'
            candidate.mkdir(mode=0o700)
            for name, raw in files.items():
                with (candidate / name).open('xb') as stream:
                    stream.write(raw)
            copied = {p.name:read(p, 65536) for p in candidate.iterdir()}
            authenticate(copied, items, self.sha, code, self.tree)
            assert copied == files and inventory() == items
            assert not out.exists() and not out.is_symlink()
            candidate.rename(out)
        self.record['inventory'] = items
        self.record['waits'] = waits
        self.record['raw'] = [[s['xml_bytes'], s['xml_sha256']] for s in stages]
        self.event('exported', 'work')

    def dispose(self) -> None:
        self.holder()
        assert clean(self.sha) == self.tree
        self.phase = 'dispose'
        for key in ('init', 'prepare', 'work', 'holder'):
            if key not in self.ids:
                continue
            cid = self.ids[key]
            self.event('remove', key)
            if key == 'holder':
                assert self.docker('stop', '--time=2', cid) == cid
            if self.record['stages'][key].get('unstarted'):
                assert self.inspect(key)['Status'] == 'created'
            else:
                state = self.stopped(key)
                if key == 'holder':
                    assert state['ExitCode'] in (0, 143)
            assert self.docker('rm', cid) == cid
            assert not self.docker('container', 'ls', '-aq', '--no-trunc', '--filter', 'id=' + cid)
            self.event('absent-id', cid)
            self.absent('container', self.tag + '-' + key)
            self.record['removed'].append(cid)
            self.persist()
        for key, name in self.volumes.items():
            assert self.volume(key) == self.record['storage'][key]
            self.event('remove', key)
            assert self.docker('volume', 'rm', name) == name
            self.absent('volume', name)
            self.record['removed'].append(name)
            self.persist()
        assert clean(self.sha) == self.tree
        self.record['unverified_absence'] = []
        self.phase = 'disposed'
        self.persist()


def downloaded(out: Path, sha: str, run: int) -> int:
    tree = clean(sha)
    assert out.resolve(strict=True) == out and re.fullmatch('[0-9a-f]{40}', sha)
    assert out.is_dir() and out.stat().st_uid == os.getuid()
    names = {p.name for p in out.iterdir()}
    assert names <= {'verified', 'admission.json', 'operation.json', 'local.go'}
    admission = receipt(read(out / 'admission.json', 65536))
    result = receipt(read(out / 'operation.json', 65536))
    assert set(admission) == set('run job runner group labels attempt started deadline sha tree branch workflow workflow_id workflow_digest selection'.split())
    assert all(type(admission[k]) is int and admission[k] > 0
               for k in ('run', 'job', 'runner', 'attempt', 'workflow_id', 'started', 'deadline'))
    assert admission['sha'] == result['sha'] == sha and admission['tree'] == tree
    assert admission['workflow'] == WORKFLOW and admission['branch']
    assert admission['group'] == 'GitHub Actions' and admission['labels'] == ['ubuntu-24.04']
    assert admission['workflow_digest'] == digest(Path(WORKFLOW).read_bytes())
    assert admission['run'] == run and admission['attempt'] == 1 and admission['selection'] == 'identity-rename'
    assert admission['started'] + 1620 == admission['deadline'] == result['deadline'] >= result['observed']
    assert result['image'] == IMAGE
    allowed = set('image sha deadline volumes containers stages removed errors status owner storage events uncertain '
                  'phase observed unverified_absence engine driver driver_bytes ram image_id image_bytes options '
                  'initial pack initialized uv prepared prework_seconds after inventory raw waits'.split())
    assert set(result) <= allowed
    status = result['status']
    assert type(status) is int and 0 <= status <= 255
    assert all(type(e) is list and len(e) == 3 and type(e[1]) is int and 0 < e[1] <= 255
               for e in result['errors'])
    assert (result['errors'][0][1] if result['errors'] else 0) == status
    events = result['events']
    ticks = [t for t, action, subject in events]
    assert all(type(t) is int and t > 0 for t in ticks) and ticks == sorted(set(ticks))
    if 'local.go' not in names:
        assert status and not result['stages'] and not result['storage'] and 'verified' not in names
        assert not events and not result['containers'] and not result['removed'] and not result['uncertain']
        assert result['phase'] in ('closure','acquisition') and result['errors'][0][0] == 'acquisition'
        assert not {'inventory','image_id','raw','waits'} & result.keys()
        return status
    check_driver(result['engine'], read(out / 'local.go', 65536), result)
    tag = f'rename-{run}-1'
    assert re.fullmatch(tag + '-[0-9a-f]{32}', result['owner'])
    assert result['volumes'] == {k: tag+'-'+k for k in ('scratch','evidence')}
    containers = result['containers']
    assert all(re.fullmatch('[a-f0-9]{64}', v) for v in containers.values())
    if 'verified' in names:
        directory = out / 'verified'
        assert directory.resolve(strict=True) == directory and directory.stat().st_uid == os.getuid()
        assert {p.name for p in directory.iterdir()} <= FILES
        files = {p.name: read(p, 65536) for p in directory.iterdir()}
        code = result['stages']['work']['code']
        authenticate(files, result['inventory'], sha, code, tree)
        stages = receipt(files['result.json'])['stages']
        waits = [{k:s[k] for k in ('pid','start','exit')} for s in stages]
        if code:
            failure = receipt(files['failure.json'])
            if failure['phase'] == 'wait':
                waits.append(failure['attempt'])
        assert encoded(result['waits']) == encoded(waits)
        assert result['raw'] == [[s['xml_bytes'], s['xml_sha256']] for s in stages]
        assert all(s['python'] == result['stages']['prepare']['tools']['.venv/bin/python'] for s in stages)
        assert not code or code == status
    if result['phase'] != 'disposed':
        assert status
        return status
    order = ('holder','init','prepare','work')
    assert set(containers) == set(order[:len(containers)]) and 'holder' in containers
    if 'verified' not in names:
        assert status and ('work' not in containers or result['stages']['work'].get('unstarted') is True)
        empty = 'init' not in containers or result['stages']['init'].get('unstarted') is True
        assert result['inventory'] == ({} if empty else {'evidence-sentinel':[40,digest(sha.encode())]})
        assert 'raw' not in result and 'waits' not in result
    assert not result['uncertain'] and not result['unverified_absence']
    assert set(containers) == set(result['stages']) <= {'holder', 'init', 'prepare', 'work'}
    if not status or 'work' in containers:
        assert result['prework_seconds'] >= 780 and len(containers) == 4
    if not status:
        assert result['ram'] >= 8192*MIB and 0 < result['image_bytes'] <= 2048*MIB
        assert re.fullmatch('sha256:[a-f0-9]{64}', result['image_id'])
        assert [k for _,action,k in events if action == 'owned'] == list(order)
        assert [k for _,action,k in events if action == 'closed'] == list(order[1:])
        assert [k for _,action,k in events if action == 'exported'] == ['work']
        for name in ('initial','initialized','prepared','after'):
            pressure(result['stages']['holder']['pressure'][name], holder=True)
            scratch, evidence = result[name]
            if name != 'after':
                assert scratch[0] >= (512 if name == 'prepared' else 2048)*MIB
                assert scratch[1] >= (12000 if name == 'prepared' else 65000)
                assert evidence[0] >= 8*MIB and evidence[1] >= 100
        for key in order:
            stage = result['stages'][key]
            if key != 'holder':
                pressure(stage['pressure'])
            assert stage['cpu'] == (5 if key == 'holder' else 195)*10**7
            assert stage['memory'] == (64 if key == 'holder' else 3840)*MIB
            assert stage['pids'] == (16 if key == 'holder' else 496)
            assert stage['network'] == ('bridge' if key == 'prepare' else 'none')
            assert all(re.fullmatch('[a-f0-9]{64}',stage[k]) for k in ('config','script','command'))
    expected = [containers[key] for key in ('init','prepare','work','holder') if key in containers]
    expected.extend(result['volumes'][key] for key in ('scratch','evidence'))
    assert len(set(expected)) == len(expected) and expected == result['removed']
    assert [name for _, action, name in events if action == 'absent-id'] == expected[:-2]
    assert [k for _, action, k in events if action == 'remove'] == [
        k for k in ('init','prepare','work','holder','scratch','evidence') if k in containers or k in result['volumes']]
    holder = result['stages']['holder']
    assert holder['name'] == tag+'-holder' and holder['live'][0] > 0 and holder['live'][1]
    assert holder['closed']['exit'] in (0,143)
    assert encoded(holder['closed']) == encoded(dict(pid=0, running=False, exit=holder['closed']['exit'], oom=False))
    assert set(result['storage']) == {'scratch','evidence'}
    for key, volume in result['storage'].items():
        limits = 'size=4g,nr_inodes=200000' if key == 'scratch' else 'size=192m,nr_inodes=10000'
        assert volume['name'] == result['volumes'][key] and volume['created']
        assert volume['options'] == dict(device='tmpfs',type='tmpfs',o=limits+',mode=1777')
    absent = [name for _, action, name in events if action == 'absent']
    assert absent[-len(expected):] == [tag+'-'+k for k in
        ('init','prepare','work','holder','scratch','evidence') if k in containers or k in result['volumes']]
    for key, seconds in [('init', 60), ('prepare', 600), ('work', 780)]:
        if key not in containers:
            continue
        stage = result['stages'][key]
        if stage.get('unstarted'):
            assert status and stage['unstarted'] is True and 'code' not in stage
            assert key == order[len(containers)-1] and 'verified' not in names
            continue
        assert type(stage['code']) is int and stage['code'] in (0, status)
        assert stage['peak_error'] is False
        assert stage['name'] == tag + '-' + key
        assert encoded(stage['closed']) == encoded(dict(pid=0, running=False, exit=stage['code'], oom=False))
        assert 0 < stage['finished'] - stage['started'] <= seconds
    return status



def archive(path: Path, metadata: dict, sha: str, run: int) -> int:
    """Caller independently supplies the Actions metadata for the original run."""
    import io
    import stat
    import zipfile
    assert metadata['name'] == f'identity-rename-{run}-1' and metadata['expired'] is False
    assert type(metadata['id']) is int and metadata['id'] > 0
    assert metadata['workflow_run']['id'] == run and metadata['workflow_run']['head_sha'] == sha
    assert path.resolve(strict=True) == path
    data = read(path, 256*MIB)
    assert metadata['size_in_bytes'] == len(data) and metadata['digest'] == 'sha256:' + digest(data)
    permitted = {'admission.json', 'operation.json', 'local.go', *('verified/'+key for key in FILES)}
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(io.BytesIO(data)) as bundle:
        root = Path(folder).resolve()
        entries = bundle.infolist()
        assert 0 < len(entries) <= len(permitted)+1
        assert len({p.filename for p in entries}) == len(entries)
        for item in entries:
            name = item.filename
            assert name == item.orig_filename and not item.flag_bits & 1
            mode = stat.S_IFMT(item.external_attr >> 16)
            if name == 'verified/':
                assert item.file_size == 0 and mode in (0,stat.S_IFDIR)
                continue
            assert name in permitted and mode in (0,stat.S_IFREG)
            assert 0 < item.file_size <= 65536 and item.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)
            with bundle.open(item) as stream:
                raw = stream.read(65537)
            assert len(raw) == item.file_size
            target = root / name
            target.parent.mkdir(exist_ok=True)
            with target.open('xb') as out:
                out.write(raw)
        return downloaded(root,sha,run)


def main() -> int:
    assert 'GH_TOKEN' not in ENV
    out = destination()
    op = Operation(receipt(read(out / 'admission.json', 65536)))
    def interrupt(signum: int, frame: object) -> None:
        op.fail(128 + signum, 'signal')
        raise InterruptedError
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    try:
        op.execute()
    except Exception as error:
        op.error(error)
    try:
        op.finish(op.record['stages'].get('work', {}).get('code', op.record['status']))
    except Exception as error:
        op.error(error)
    try:
        files = list(out.rglob('*'))
        assert len(files) <= 14000 and sum(len(read(p,65536)) for p in files if p.is_file()) <= 256*MIB
    except Exception as error:
        op.error(error)
    if time.time() > op.deadline:
        op.fail(124, 'deadline')
    return op.record['status']


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit(125)
    if sys.argv[1:] == ['admit']:
        admission()
    elif sys.argv[1:2] == ['archive']:
        path, meta, commit, number = sys.argv[2:]
        sys.exit(archive(Path(path), json.loads(read(Path(meta),65536), object_pairs_hook=unique), commit, int(number)))
    elif sys.argv[1:2] == ['verify']:
        folder, commit, number = sys.argv[2:]
        sys.exit(downloaded(Path(folder), commit, int(number)))
    elif not sys.argv[1:]:
        sys.exit(main())
    else:
        raise SystemExit(2)
