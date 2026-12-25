"""Single hosted support operation. Only the outer admission reads Actions metadata."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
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

if __package__:
    from .work import BASE, NODES, clean, digest, encoded, git, read, unique, verify, raw_case, receipt
else:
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
const binding=process.argv[4]
let scratch
if (binding) {
 const fd=f.openSync('/scratch',f.constants.O_RDONLY|f.constants.O_DIRECTORY|f.constants.O_NOFOLLOW)
 const stamp=s=>[s.dev,s.ino,s.ctimeNs,s.mtimeNs].map(String)
 const before=stamp(f.fstatSync(fd,{bigint:true}))
 const dir=f.opendirSync('/proc/self/fd/'+fd)
 let count=0
 for(let entry; (entry=dir.readSync())!==null;) {
   if(++count>9000 || entry.name==='naming-tests' || process.argv[3]==='empty') process.exit(94)
 }
 dir.closeSync()
 if(JSON.stringify(before)!==JSON.stringify(stamp(f.lstatSync('/scratch',{bigint:true})))) process.exit(95)
 f.closeSync(fd)
 scratch=[binding,before,'absent']
}
if (process.argv[3]==='empty') {
 if (!binding || f.readdirSync('/evidence').length) process.exit(89)
} else {
 const s=f.lstatSync(source)
 if(!s.isFile()||s.nlink!==1||s.uid!==1000||s.size!==40||!checked(source,s).equals(Buffer.from(process.argv[1]))) process.exit(89)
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
console.log(JSON.stringify(binding ? [items,scratch] : items))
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


def work_window(stage: dict) -> int:
    # Use both the controller's monotonic span and the recorded wall window.
    # Decimal preserves the serialized timestamps without a floating epsilon.
    elapsed = stage['elapsed_ns']
    assert type(elapsed) is int and 0 < elapsed <= 780_000_000_000
    wall = Decimal(str(stage['finished'])) - Decimal(str(stage['launched']))
    return min(elapsed, int(wall * 1_000_000_000))


def authenticate(files: dict[str, bytes], inventory: dict, sha: str, code: int, tree: str, stage: dict) -> None:
    assert set(files) <= FILES and all(0 < len(v) <= 65536 for v in files.values())
    assert encoded(inventory) == encoded({k: [len(v), digest(v)] for k, v in files.items()})
    verify(files, sha, code, tree, window_ns=work_window(stage))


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


def created(state: dict) -> list:
    assert type(state) is dict
    facts = [state.get(k) for k in ('Status','Running','Pid')]
    assert encoded(facts) == encoded(['created',False,0]), 'invalid created state'
    return facts


def live(state: dict) -> list:
    assert state['Status'] == 'running' and state['Running'] is True
    assert type(state['Pid']) is int and state['Pid'] > 0
    assert type(state['StartedAt']) is str and state['StartedAt']
    return [state['Pid'],state['StartedAt']]


def exited(state: dict) -> dict:
    assert state['Status'] == 'exited' and state['Running'] is False
    assert type(state['Pid']) is int and state['Pid'] == 0
    assert type(state['ExitCode']) is int and 0 <= state['ExitCode'] <= 255
    assert state['OOMKilled'] is False and state['Error'] == ''
    return dict(pid=state['Pid'], running=state['Running'], exit=state['ExitCode'], oom=state['OOMKilled'])


def scratch_binding(record: dict, mode: str, previous_tick: int) -> str:
    return digest(encoded([record['owner'],record['sha'],record['storage'],record['containers'],
                           record['stages']['holder']['live'],mode,previous_tick]))


def scratch_stamp(proof: list, binding: str) -> list:
    assert type(proof) is list and len(proof) == 3, 'missing scratch observation'
    token, stamp, entry = proof
    assert token == binding and entry == 'absent', 'invalid scratch observation'
    assert type(stamp) is list and len(stamp) == 4 and all(
        type(v) is str and re.fullmatch('[1-9][0-9]{0,19}',v) for v in stamp), 'invalid scratch stamp'
    return stamp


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
        self.record = dict(image=IMAGE, sha=self.sha, admission=digest(encoded(admission)),
                           deadline=self.deadline, volumes=self.volumes,
                           containers=self.ids, stages={}, removed=[], errors=[], status=0,
                           owner=self.owner, storage={}, events=[], uncertain=[])
        self.phase = 'acquisition'
        self.persist()

    def persist(self) -> None:
        if self.record['status']:
            self.record['unverified_absence'] = [c for c in [*self.ids.values(), *self.volumes.values()]
                                                 if c not in self.record['removed']]
        self.record['phase'] = self.phase
        self.record['observed'] = time.time()
        data = encoded(self.record)
        assert len(data) <= 65536
        out = destination() / 'operation.json'
        with tempfile.NamedTemporaryFile(dir=out.parent.parent, delete=False) as stream:
            stream.write(data)
        os.replace(stream.name, out)

    def event(self, action: str, key: object) -> None:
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
        self.record['errors'].append([self.phase, code, reason])
        self.event('error',self.record['errors'][-1])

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
            self.event('volume-owned', [name,self.owner,digest(encoded(self.record['storage'][key]))])

    def inspect(self, key: str) -> dict:
        cid = self.ids[key]
        item, = json.loads(self.docker('inspect', cid, cap=MIB), object_pairs_hook=unique)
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
        if self.phase == key and 'config' not in stage:
            stage.update(config=digest(encoded(host)), cpu=host['NanoCpus'], pids=host['PidsLimit'],
                         memory=host['Memory'], network=host['NetworkMode'], log=host['LogConfig'])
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
        started = time.time()
        if key == 'work' and started > self.deadline - 900:
            raise TimeoutError('work creation')
        self.record['stages'][key] = stage = dict(name=name, started=started, script=digest(encoded(args)),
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
            stage['recovered'] = cid
        self.ids[key] = cid
        self.persist()
        state = self.inspect(key)
        facts = created(state)
        self.record['uncertain'].remove(name)
        self.event('owned', [key,cid,self.owner,digest(encoded(stage)),facts])
        if self.record['status']:
            raise RuntimeError('creation receipt lost')
        self.event('start', key)
        if holder:
            self.docker('start', cid)
            stage['live'] = live(self.inspect(key))
            stage['pressure'] = {}
            self.event('mounted', stage['live'])
            self.limit = stage_limit
            return 0
        if key == 'work':
            stage['launched'] = time.time()
            if self.deadline - 120 - stage['launched'] < 780:
                raise TimeoutError('work admission')
            launch_ns = time.monotonic_ns()
        output = ''
        try:
            stage['attempted'] = True
            output = self.docker('start', '-ai' if data else '-a', cid, timeout=seconds, data=data, cap=8*MIB)
            stage['output'] = digest(output.encode())
        except subprocess.CalledProcessError as error:
            stage['start_check'] = 'reporting'
            self.error(error)
            stage['start_check'] = 'inspecting'
        self.limit = stage_limit
        state = self.stopped(key)
        if state['ExitCode'] and not self.record['status']:
            self.fail(state['ExitCode'], 'workload')
        if key == 'work':
            stage['elapsed_ns'] = time.monotonic_ns() - launch_ns
        stage.update(finished=time.time(), code=state['ExitCode'], peak_error=state['OOMKilled'])
        self.event('exited', [key,cid,state['ExitCode']])
        if key == 'work' and stage['finished'] > self.deadline-120:
            raise TimeoutError('disposal reserve')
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
        stage = self.record['stages'][key]
        if self.phase == key and stage.get('start_check') == 'inspecting':
            stage['start_check'] = 'invalid'
            if state.get('Status') == 'created':
                stage['start_state'] = created(state)
                stage['start_check'] = 'created'
                raise AssertionError('start did not run')
        facts = exited(state)
        if self.phase == key and stage.get('start_check') == 'invalid':
            stage['start_check'] = 'exited'
        if 'code' in stage:
            assert stage['code'] == state['ExitCode']
        assert encoded(stage.setdefault('closed',facts)) == encoded(facts)
        return state

    def space(self, key: str) -> None:
        self.holder()
        values = json.loads(self.docker('exec', self.ids['holder'], 'node', '-e', PRESSURE, timeout=10))
        self.record['stages']['holder'].setdefault('pressure', {})[key] = values
        pressure(values, holder=True)
        assert values[1] <= 56*MIB and values[7] <= 12
        assert shutil.disk_usage('.').free >= 512*MIB
        stats = json.loads(self.docker('exec', self.ids['holder'], 'node', '-e', SPACE, timeout=10))
        self.record[key] = stats
        self.holder()
        self.event('sample',[key,self.record['stages']['holder']['live'],digest(encoded([values,stats]))])
        check_space(key,stats)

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
        assert self.deadline == self.admission['started'] + 1620
        self.record['prework_seconds'] = self.deadline-120-time.time()
        self.persist()
        assert self.record['prework_seconds'] >= 780
        self.launch('work', COMMON + WORK, 780)

    def holder(self) -> None:
        state = self.inspect('holder')
        assert encoded(live(state)) == encoded(self.record['stages']['holder']['live'])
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
                if stage['name'] in self.record['uncertain']:
                    self.persist()
                    continue  # A fresh read cannot confer missing ownership.
                if state['Status'] == 'created':
                    facts = created(state)
                    assert 'closed' not in stage
                    stage['unstarted'] = True
                    self.event('created-closure',[key,self.ids[key],facts])
                else:
                    if state['Status'] == 'running':
                        live(state)
                        assert 'code' not in stage and stage.get('attempted') is True
                        self.event('stop', key)
                        assert self.docker('stop', '--time=10', self.ids[key], timeout=15) == self.ids[key]
                    else:
                        assert encoded(exited(state)) == encoded(stage['closed'])
                    stopped = self.stopped(key)
                    assert stage['code'] == stopped['ExitCode']
                self.event('closed', key)
            except Exception as exc:
                self.event('closure-failed',key)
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
        try:
            self.export(code)
        except Exception as error:
            self.error(error)
            self.space('failed_export')
            return
        self.space('post_export')
        assert self.deadline == self.admission['started'] + 1620 and time.time() < self.deadline
        sequence(self.record,self.admission['run'],True,(destination()/'verified').exists(),before_removal=True)
        self.dispose()

    def binary(self, path: str, cap: int) -> bytes:
        return command(['docker', 'exec', self.ids['holder'], 'node', '-e', READ, path, str(cap)],
                       min(10, self.limit-time.time()), cap=cap)

    def export(self, code: int) -> None:
        empty = 'init' not in self.ids or self.record['stages']['init'].get('unstarted', False)
        no_work = 'work' not in self.ids or self.record['stages']['work'].get('unstarted')
        mode = 'empty' if empty else 'initialized'
        stamps = []
        def inventory() -> dict:
            binding = scratch_binding(self.record,mode,self.record['events'][-1][0]) if no_work else ''
            response = json.loads(self.docker('exec', self.ids['holder'], 'node', '-e', INVENTORY,
                                              self.sha, json.dumps(sorted(FILES)), mode, binding,
                                              timeout=10), object_pairs_hook=unique)
            if not no_work:
                return response
            assert type(response) is list and len(response) == 2, 'missing prefix inventory'
            items, proof = response
            stamp = scratch_stamp(proof,binding)
            assert not stamps or stamp == stamps[0], 'scratch changed'
            stamps.append(stamp)
            self.event('scratch',proof)
            return items
        items = inventory()
        assert set(items) <= FILES
        files = {name: self.binary('/evidence/' + name, 65536) for name in items}
        if no_work:
            assert self.record['status'] and files == ({} if empty else {'evidence-sentinel': self.sha.encode()})
            assert encoded(items) == encoded({k:[len(v),digest(v)] for k,v in files.items()})
            assert encoded(inventory()) == encoded(items)
            self.holder()
            self.record['inventory'] = items
            self.event('exported','prefix')
            return
        source = receipt(self.binary('/scratch/naming-tests/manifest.json', 65536))
        assert encoded(source) == encoded(items)
        authenticate(files, items, self.sha, code, self.tree, self.record['stages']['work'])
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
            authenticate(copied, items, self.sha, code, self.tree, self.record['stages']['work'])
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
        assert time.time() < self.deadline
        self.phase = 'dispose'
        for key in ('init', 'prepare', 'work', 'holder'):
            if key not in self.ids:
                continue
            cid = self.ids[key]
            self.event('remove', key)
            if key == 'holder':
                assert self.docker('stop', '--time=2', cid) == cid
            if self.record['stages'][key].get('unstarted'):
                facts = created(self.inspect(key))
                self.event('created-removal',[key,cid,facts])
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


def sequence(result: dict, run: int, driver: bool, verified: bool, *, before_removal: bool = False) -> None:
    """Consume one chronological transcript, including incomplete acquisition and disposal."""
    tag = f'rename-{run}-1'
    assert re.fullmatch(tag+'-[0-9a-f]{32}',result['owner'])
    volumes = {k:tag+'-'+k for k in ('scratch','evidence')}
    assert result['volumes'] == volumes
    stages, ids = result['stages'], result['containers']
    assert len(set(ids.values())) == len(ids) and all(re.fullmatch('[0-9a-f]{64}',v) for v in ids.values())
    events = list(result['events'])
    ticks = [t for t,action,key in events]
    assert all(type(t) is int and t > 0 for t in ticks) and ticks == sorted(set(ticks))
    status, phase = result['status'], result['phase']
    assert type(result['observed']) in (float,int) and result['deadline']-1620 <= result['observed'] <= result['deadline']
    order = ('holder','init','prepare','work')
    phases = ('acquisition',*order,'closure','export','dispose','disposed')
    errors = result['errors']
    assert type(status) is int and 0 <= status <= 255 and (errors[0][1] if errors else 0) == status
    assert all(type(code) is int and 0 < code <= 255 and type(reason) is str and reason
               for where,code,reason in errors)
    assert encoded([data for _,action,data in events if action=='error']) == encoded(errors)
    # Errors are journal entries, consumed at the same cut as the action.
    consumed = []
    # Only known causes at this cut can authenticate a prefix. Command
    # exceptions and interrupts never pass through as generic class names.
    storage_errors = ('OSError','FileNotFoundError','PermissionError','FileExistsError')
    validation = ('AssertionError','ValueError','TypeError','KeyError','IndexError',
                  'JSONDecodeError','UnicodeDecodeError',*storage_errors)
    def failure(where: str, *, command: bool = True, exit_code: int | None = None,
                causes: tuple = validation, creation_timeout: bool = False) -> bool:
        if not events or events[0][1] != 'error' or events[0][2][0] != where:
            return False
        _, code, reason = events.pop(0)[2]
        if reason.startswith('command exit '):
            raw = int(reason.removeprefix('command exit '))
            assert command, 'command after operation'
            assert raw != 0 and reason == f'command exit {raw}' and code == (raw if raw > 0 else 128-raw)
        elif reason == 'workload':
            assert exit_code == code
        elif reason == 'timeout':
            assert (command or creation_timeout) and code == 124, 'timeout after operation'
        elif reason == 'signal':
            assert code in (130,143)
            # interrupt records the signal, then raises into the active handler.
            assert take('error', [where,125,'InterruptedError'],False), 'unpaired interrupt'
        else:
            assert code == 125 and reason in causes, 'unexpected operation error'
        if exit_code:
            assert not consumed and code == exit_code
            # Only a successful docker start -a returns output to launch.
            if 'output' in stages[where]:
                assert reason == 'workload'
            else:
                assert reason.startswith('command exit ')
        consumed.append(where)
        return True

    def unstarted(key: str, stage: dict, intent: bool, recovered: bool, fields: set) -> None:
        # Consume the entire remaining launch, up to the independent closure.
        # In particular, an intent is neither a clock reading nor a command.
        def cause(operation: str, allowed: tuple = (), *, command: bool = False) -> None:
            event = events[0][1:] if events else None
            try:
                assert failure(key, command=command, causes=allowed)
            except AssertionError as error:
                raise AssertionError(f'{key} expected {operation}, got {event}') from error

        assert status and not verified
        assert 'waits' not in result and 'raw' not in result, 'unstarted work evidence'
        if not intent:
            if recovered:
                cause('lost create return or interrupted ownership', ('RuntimeError',*storage_errors))
            else:
                cause('interrupted ownership', storage_errors)
        elif key == 'work' and 'launched' not in stage:
            cause('interrupted start intent', storage_errors)
        elif key == 'work' and stage['launched'] > cutoff-780:
            assert 'attempted' not in stage, 'start command after admission deadline'
            assert take('error',[key,124,'timeout'],False), 'expected admission timeout'
            consumed.append(key)
        elif 'attempted' not in stage:
            # Work has already persisted intent if it sampled the clock.
            cause('interruption before start command', () if key == 'work' else storage_errors)
        else:
            fields.add('attempted')
            assert stage['attempted'] is True, 'expected start attempt'
            if 'start_check' in stage:
                fields.add('start_check')
                assert events and events[0][1] == 'error' and events[0][2][2].startswith('command exit '), (
                    'expected failed start command')
                cause('failed start command', command=True)
                check = stage['start_check']
                if check == 'reporting':
                    cause('interrupted command reporting', storage_errors)
                elif check == 'inspecting':
                    # inspect reads one JSON object and checks its identity,
                    # configuration and state. No positional indexing here.
                    cause('failed stopped inspection', (*storage_errors,'UnicodeDecodeError','JSONDecodeError',
                          'AssertionError','ValueError','TypeError','KeyError'), command=True)
                else:
                    assert check == 'created', 'expected created before closure'
                    fields.add('start_state')
                    assert encoded(stage.get('start_state')) == encoded(['created',False,0]), 'invalid start state'
                    assert take('error',[key,125,'AssertionError'],False), 'missing stopped assertion'
            else:
                # CalledProcessError is caught. Other transport failures escape.
                assert not (events and events[0][1] == 'error' and
                            events[0][2][2].startswith('command exit ')), 'missing stopped inspection'
                cause('start transport failure', (*storage_errors,'UnicodeDecodeError'), command=True)
        assert not events or events[0][1] != 'error' or events[0][2][0] != key, 'extra start error'
        assert set(stage) == fields, 'unexpected unstarted payload fields'

    positions = [phases.index(e[0]) for e in errors] + [phases.index(phase)]
    assert positions == sorted(positions)
    assert status or phase == ('export' if before_removal else 'disposed')
    reached = {'acquisition'}
    expected = set('image sha admission deadline volumes containers stages removed errors status owner storage events uncertain phase observed'.split())
    if status or phase == 'disposed':
        expected.add('unverified_absence')
    uncertain, removed, owned, closed = [], [], [], []
    def take(action: str, key: object, required: bool = True) -> bool:
        if events and encoded(events[0][1:]) == encoded([action,key]):
            events.pop(0)
            return True
        assert not required, (action,key)
        return False

    def sample(name: str) -> None:
        expected.add(name)
        h = stages['holder']
        values = h['pressure'][name]
        pressure(values,holder=True)
        assert values[1] <= 56*MIB and values[7] <= 12
        for prior in samples:
            assert all(values[i] >= h['pressure'][prior][i] for i in (1,7,8))
        samples.add(name)
        take('sample',[name,h['live'],digest(encoded([h['pressure'][name],result[name]]))])
        check_space(name,result[name])

    samples = set()
    storage, options = {}, {}
    if 'engine' in result:
        expected.add('engine')
        assert re.fullmatch('[0-9a-zA-Z.+_-]{1,64}',result['engine'])
    if 'driver' in result:
        expected.update(('driver','driver_bytes','ram'))
        assert result['engine'] == ENGINE and type(result['ram']) is int and result['ram'] >= 8192*MIB
        assert type(result['driver_bytes']) is int and 0 <= result['driver_bytes'] <= 65536
        assert re.fullmatch('[0-9a-f]{64}',result['driver'])
    pulled = driver and take('pull','image',False) and take('pulled','image',False)
    if pulled:
        expected.update(('image_id','image_bytes'))
        assert type(result['image_bytes']) is int and 0 < result['image_bytes'] <= 2048*MIB
        assert re.fullmatch('sha256:[a-f0-9]{64}',result['image_id'])
        for key,name in volumes.items():
            if not take('absent',name,False) or not take('volume-create',name,False):
                break
            expected.add('options')
            opts = 'size=4g,nr_inodes=200000' if key == 'scratch' else 'size=192m,nr_inodes=10000'
            options[key] = opts+',mode=1777'
            if key not in result['storage']:
                uncertain.append(name)
                break
            volume = result['storage'][key]
            assert isinstance(volume['created'],str) and volume['created']
            storage[key] = dict(created=volume['created'],name=name,
                                options=dict(type='tmpfs',device='tmpfs',o=options[key]))
            take('volume-owned',[name,result['owner'],digest(encoded(volume))])
    assert result['storage'] == storage and result.get('options',{}) == options
    assert set(stages) == set(order[:len(stages)]) and set(ids) == set(order[:len(ids)]) <= set(stages)
    previous = result['deadline']-1620
    cutoff = result['deadline']-120
    failure('acquisition', command=len(storage) < 2)
    ready = len(storage) == 2 and not consumed
    last = None
    for key in order:
        if not ready:
            break
        reached.add(key)
        holder = key == 'holder'
        name = tag+'-'+key
        if not take('absent',name,False):
            # docker ls decodes text and checks the cap and empty result.
            assert failure(key, causes=(*storage_errors,'UnicodeDecodeError','AssertionError'))
            break
        if not take('create',key,False):
            # No command between journaling absence and recording intent.
            # Only work checks the clock here, strictly after the last
            # admissible start. The final observation must permit that cut.
            late = key == 'work' and result['observed'] > cutoff-780
            assert failure(key, command=False, causes=storage_errors, creation_timeout=late)
            break
        last = key
        stage = stages[key]
        fields = set('name started script command'.split())
        assert stage['name'] == name and type(stage['started']) in (float,int)
        assert previous <= stage['started'] <= result['observed']
        assert all(re.fullmatch('[0-9a-f]{64}',stage[k]) for k in ('script','command'))
        if 'config' in stage:
            fields.update('config cpu memory pids network log'.split())
            assert re.fullmatch('[0-9a-f]{64}',stage['config'])
            assert encoded([stage[k] for k in ('cpu','memory','pids','network','log')]) == encoded([
                (5 if holder else 195)*10**7,(64 if holder else 3840)*MIB,16 if holder else 496,
                'bridge' if key == 'prepare' else 'none',
                dict(Type='local',Config={'max-size':'64k' if holder else '2m','max-file':'1','compress':'false'})])
        recovered = 'recovered' in stage
        if recovered:
            fields.add('recovered')
            assert key in ids and stage['recovered'] == ids[key], 'expected recovered create ID'
            # Only command execution, text decoding and full-ID validation are
            # caught here. Inspection (including JSON) follows the lookup.
            event = events[0][1:] if events else None
            try:
                assert failure(key, causes=(*storage_errors,'UnicodeDecodeError','AssertionError'))
            except AssertionError as error:
                raise AssertionError(f'{key} expected create command failure before recovery, got {event}') from error
        if key == 'work':
            assert sampled <= stage['started'] <= cutoff-780
        if key in ids and events and events[0][1] == 'owned':
            assert take('owned',[key,ids[key],result['owner'],digest(encoded(
                {k:stage[k] for k in fields})),['created',False,0]],False), 'invalid ownership observation'
        else:
            assert failure(key)
            if key not in ids:
                failure(key, causes=(*storage_errors,'UnicodeDecodeError','AssertionError'))
            uncertain.append(name)
            assert set(stage) == fields
            break
        assert 'config' in fields
        owned.append(key)
        start_tick = events[0][0] if events else None
        started = take('start',key,False)
        assert not (started and recovered), 'start intent after recovered create'
        if key == 'work' and 'launched' in stage:
            fields.add('launched')
            assert started and type(stage['launched']) in (float,int), 'expected intent before launch sample'
            assert stage['started'] <= stage['launched'] <= result['observed'], 'launch outside observation'
        if not holder and stage.get('unstarted') is True:
            fields.add('unstarted')
            unstarted(key,stage,started,recovered,fields)
            break
        if not holder and started:
            fields.add('attempted')
            assert stage.get('attempted') is True, 'expected start attempt'
            if key == 'work':
                assert 'launched' in stage and stage['launched'] <= cutoff-780, 'expected timely work admission'
        ready = False
        # A command can still fail during start or the next space sample.
        # No start command remains after an exit, even a nonzero one.
        command_pending = started
        if holder:
            if started and 'live' in stage:
                fields.update(('live','pressure'))
                pid,stamp = stage['live']
                assert type(pid) is int and pid > 0 and type(stamp) is str and stamp
                take('mounted',stage['live'])
                previous = stage['started']
                if 'initial' in result:
                    sample('initial')
                    if 'pack' in result:
                        expected.add('pack')
                        size,checksum = result['pack']
                        assert type(size) is int and 0 < size <= 512*MIB and re.fullmatch('[0-9a-f]{64}',checksum)
                        ready = True
                        command_pending = False
            if 'closed' in stage:
                fields.add('closed')
        elif started and 'code' in stage:
            fields.update(('finished','code','closed','peak_error'))
            code = stage['code']
            assert type(code) is int and code in (0,status) and stage['peak_error'] is False
            assert encoded(stage['closed']) == encoded(dict(pid=0,running=False,exit=code,oom=False))
            previous = stage['finished']
            assert type(previous) in (float,int) and previous <= result['observed']
            assert 0 < previous-stage['started'] <= {'init':60,'prepare':600,'work':780}[key]
            if key == 'work':
                fields.add('elapsed_ns')
                assert stage['launched'] < previous <= cutoff and work_window(stage) > 0
            if code:
                assert failure(key, exit_code=code)
                if 'output' not in stage:
                    fields.add('start_check')
                    assert stage.get('start_check') == 'exited', 'expected exited after failed start command'
            assert events, 'missing exit event'
            exit_tick = events[0][0]
            take('exited',[key,ids[key],code])
            if key == 'work':
                assert stage['elapsed_ns'] <= exit_tick - start_tick, 'work exceeds event span'
            command_pending = not code and key in ('init','prepare')
            if 'output' in stage:
                fields.add('output')
                assert re.fullmatch('[0-9a-f]{64}',stage['output'])
            if not code:
                fields.update(('pressure','output'))
                pressure(stage['pressure'])
                if key == 'prepare':
                    fields.add('tools')
                    tools = stage['tools']
                    assert set(tools) == set('uv.lock web/package-lock.json web/dist/index.html .venv/bin/python /usr/local/bin/node'.split())
                    assert all(re.fullmatch('[0-9a-f]{64}',v) for v in tools.values())
                    for path in ('uv.lock','web/package-lock.json'):
                        assert tools[path] == digest(Path(path).read_bytes())
                if key == 'init' and 'initialized' in result:
                    sample('initialized')
                    command_pending = False
                    if 'uv' in result:
                        expected.add('uv')
                        assert re.fullmatch('[0-9a-f]{64}',result['uv'])
                        ready = True
                if key == 'prepare' and 'prepared' in result:
                    sample('prepared')
                    command_pending = False
                    expected.add('prework_seconds')
                    seconds = result['prework_seconds']
                    assert type(seconds) in (float,int) and 0 <= seconds <= 1500
                    sampled = cutoff-seconds
                    assert previous <= sampled <= result['observed']
                    ready = seconds >= 780
        assert set(stage) == fields
        if key in ('init','prepare') and stage.get('code'):
            # execute asserts only if launch returns. Persisting exited
            # or the final stage can fail, or the handler can interrupt.
            assert failure(key, command=False, causes=(*storage_errors,'AssertionError')), 'missing stage cause'
            assert not events or events[0][1] != 'error' or events[0][2][0] != key, 'extra stage cause'
        else:
            # A completed sample or validated work result leaves only
            # persistence and interrupts. A short prework budget asserts.
            causes = validation if command_pending else storage_errors
            if key == 'prepare' and 'prepared' in result and not ready:
                causes = (*storage_errors,'AssertionError')
            if failure(key, command=command_pending, causes=causes):
                ready = False
        if consumed:
            assert consumed[0] == key
            ready = False
    assert not stages or last == order[len(stages)-1]
    if last is not None and last not in owned:
        assert phase in ('closure',last) and status
    if not driver:
        assert not stages and phase in ('closure','acquisition')
    assert status or (stages['work']['code'] == 0 and set(ids) == set(order))
    assert result['uncertain'] == uncertain
    if 'work' in stages and 'code' not in stages['work']:
        assert status
    if errors and errors[0][0] in order:
        assert errors[0][0] in reached and (last is None or order.index(last) <= order.index(errors[0][0]))
    if errors and errors[0][0] == 'acquisition':
        assert not stages
    if not consumed:
        assert last == 'work' and stages[last]['code'] == 0
    reached.add('closure')
    for key in owned[1:]:
        if take('stop',key,False):
            assert status and 'code' not in stages[key] and 'unstarted' not in stages[key]
        if stages[key].get('unstarted'):
            assert take('created-closure',[key,ids[key],['created',False,0]],False), 'invalid closure observation'
        if take('closed',key,False):
            assert 'code' in stages[key] or stages[key].get('unstarted') is True
            closed.append(key)
        else:
            take('closure-failed',key)
            assert failure('closure')
    if phase == 'closure':
        failure('closure')
        assert consumed
    exported = 'inventory' in result
    if 'after' in result or exported:
        assert not any('unstarted' in stages[k] for k in owned[:-1])
        assert 'closure' not in consumed and owned and closed == owned[1:] and not uncertain and set(owned) == set(ids)
        reached.add('export')
        sample('after')
        if 'work' not in ids or stages['work'].get('unstarted'):
            mode = 'empty' if 'init' not in ids or stages['init'].get('unstarted') else 'initialized'
            stamps = []
            while events and events[0][1] == 'scratch':
                binding = scratch_binding(result,mode,ticks[len(ticks)-len(events)-1])
                stamps.append(scratch_stamp(events.pop(0)[2],binding))
            assert not exported or len(stamps) == 2, 'missing scratch observation'
            assert len(stamps) <= 2 and (len(stamps) < 2 or stamps[0] == stamps[1]), 'scratch changed'
    if exported:
        expected.add('inventory')
        assert verified == ('work' in ids and not stages['work'].get('unstarted'))
        if verified:
            expected.update(('raw','waits'))
            take('exported','work')
        else:
            empty = 'init' not in ids or stages['init'].get('unstarted')
            assert status and encoded(result['inventory']) == encoded(
                {} if empty else {'evidence-sentinel':[40,digest(result['sha'].encode())]})
            take('exported','prefix')
    assert not verified or exported
    if phase == 'export' and not before_removal and 'post_export' not in result:
        assert failure('export')
    if 'failed_export' in result:
        assert 'export' in consumed and status and phase == 'export' and not exported and 'after' in samples
        sample('failed_export')
    if 'post_export' in result:
        assert exported
        sample('post_export')
        reached.add('dispose')
        if phase == 'export' and not before_removal:
            assert failure('export')
    if 'holder' in stages:
        assert set(stages['holder'].get('pressure',{})) == samples
    if before_removal or phase in ('dispose','disposed'):
        assert 'post_export' in samples and (status or verified)
    if not status:
        assert owned == list(order) and verified
    holder_stop = False
    if phase in ('dispose','disposed'):
        for key in [*closed,'holder',*volumes]:
            identifier = ids.get(key,volumes.get(key))
            if not take('remove',key,False):
                break
            if key in ids and stages[key].get('unstarted'):
                if not take('created-removal',[key,identifier,['created',False,0]],False):
                    assert phase == 'dispose' and events and events[0][1] == 'error', 'invalid removal observation'
                    break
            if key == 'holder':
                if 'closed' not in stages[key]:
                    # Intent can precede a failed stop or inspection. Only
                    # the disposal error below can end this prefix.
                    assert phase == 'dispose' and events and events[0][1] == 'error', 'missing holder stop'
                    break
                end = stages[key]['closed']
                assert type(end) is dict and type(end.get('exit')) is int, 'invalid holder stop'
                assert end['exit'] in (0,143), 'invalid holder stop'
                facts = dict(pid=0,running=False,exit=end['exit'],oom=False)
                assert encoded(end) == encoded(facts), 'invalid holder stop'
                holder_stop = True
            if key in ids and not take('absent-id',identifier,False):
                break
            if not take('absent',tag+'-'+key,False):
                break
            removed.append(identifier)
        if phase == 'dispose':
            assert failure('dispose')
        if phase == 'disposed':
            assert len(removed) == len(ids)+2 and holder_stop
            reached.add('disposed')
    if before_removal:
        assert phase == 'export' and 'export' not in consumed and 'closure' not in consumed
    assert holder_stop == ('closed' in stages.get('holder',{}))
    assert phase in ('dispose','disposed') or not removed
    assert not events and result['removed'] == removed and set(result) == expected
    assert phase in reached and all(e[0] in reached for e in errors)
    residual = sorted(set([*ids.values(),*volumes.values()])-set(removed))
    if 'unverified_absence' in result:
        assert sorted(result['unverified_absence']) == residual


def check_space(key: str, stats: list) -> None:
    scratch,evidence = stats
    assert all(len(row)==2 and all(type(v) is int and v > 0 for v in row) for row in stats)
    assert evidence[0] >= 8*MIB and evidence[1] >= 100
    minimum = {'initial':(2048,65000),'initialized':(2048,65000),'prepared':(512,12000),
               'failed_export':(86,1000),'after':(86,1000),'post_export':(86,1000)}[key]
    assert scratch[0] >= minimum[0]*MIB and scratch[1] >= minimum[1]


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
    assert result['image'] == IMAGE and result['admission'] == digest(encoded(admission))
    assert type(result['deadline']) is int and type(result['observed']) in (float,int)
    assert admission['started'] <= result['observed']
    status = result['status']
    if 'local.go' in names:
        check_driver(result['engine'],read(out/'local.go',65536),result)
    else:
        assert status and result['errors'][0][0] == 'acquisition'
    sequence(result,run,'local.go' in names,'verified' in names)
    if 'verified' in names:
        directory = out / 'verified'
        assert directory.resolve(strict=True) == directory and directory.stat().st_uid == os.getuid()
        assert {p.name for p in directory.iterdir()} <= FILES
        files = {p.name: read(p, 65536) for p in directory.iterdir()}
        code = result['stages']['work']['code']
        authenticate(files, result['inventory'], sha, code, tree, result['stages']['work'])
        stages = receipt(files['result.json'])['stages']
        waits = [{k:s[k] for k in ('pid','start','exit')} for s in stages]
        if code:
            failure = receipt(files['failure.json'])
            if failure['phase'] == 'wait':
                waits.append(failure['attempt'])
        assert encoded(result['waits']) == encoded(waits)
        assert encoded(result['raw']) == encoded([[s['xml_bytes'], s['xml_sha256']] for s in stages])
        assert all(s['python'] == result['stages']['prepare']['tools']['.venv/bin/python'] for s in stages)
        assert not code or code == status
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
