"""Finite interpreter and disposal controls. File stand-ins cannot certify Docker teardown."""
from __future__ import annotations

import ast
from typing import Callable
from contextlib import nullcontext, redirect_stdout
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

if __package__:
    from . import hosted, work
    from .work import MODULE, NODES, digest, encoded, git, interpreter_digest, junit
else:
    import hosted
    import work
    from work import MODULE, NODES, digest, encoded, git, interpreter_digest, junit


class Resources(hosted.Operation):
    """Isolate the Docker transport. Run the real closure, export and removal gates."""

    def __init__(self, root: Path, fault: str | int, status: int, files: dict, scratch: Path, *,
                 workload=False, until: str | None = None) -> None:
        self.root = root
        self.fault = fault
        self.disposal_fault = ''
        self.disposal_calls = []
        self.running = True
        self.files, self.scratch = files, scratch
        self.copied = False
        self.inventory_reads = 0
        if until:
            self.scratch = root/'scratch'/'naming-tests'
            self.scratch.parent.mkdir()
            (root/'evidence').mkdir()
        start = int(time.time())-12
        super().__init__(dict(sha=git('rev-parse', 'HEAD'), tree=git('rev-parse', 'HEAD^{tree}'),
                              run=1, started=start, deadline=start+1620))
        self.admission.update(job=2,runner=3,group='GitHub Actions',labels=['ubuntu-24.04'],attempt=1,
            branch='task/control',workflow=hosted.WORKFLOW,workflow_id=4,
            workflow_digest=digest(Path(hosted.WORKFLOW).read_bytes()),selection='identity-rename')
        self.record['admission'] = digest(encoded(self.admission))
        h = digest(b'control')
        self.record.update(engine='28.0.4',driver=digest(b'x'*12079),driver_bytes=12079,
                           ram=8192<<20,image_bytes=1,image_id='sha256:'+h,options={})
        self.event('pull','image')
        self.event('pulled','image')
        for key,name in self.volumes.items():
            self.event('absent',name)
            self.event('volume-create',name)
            (root/name).touch(exist_ok=False)
            volume = self.record['storage'][key] = self.volume(key)
            self.record['options'][key] = volume['options']['o']
            self.event('volume-owned',[name,self.owner,digest(encoded(volume))])
        for i,key in enumerate(('holder','init','prepare','work')):
            if key == until:
                break
            holder = key == 'holder'
            cid = self.ids[key] = digest(key.encode())
            (root/cid).touch(exist_ok=False)
            self.phase = key
            stage = self.record['stages'][key] = dict(name=self.tag+'-'+key,started=start+2*i,
                config=h,script=h,command=h,cpu=(5 if holder else 195)*10**7,
                memory=(64 if holder else 3840)<<20,pids=16 if holder else 496,
                network='bridge' if key=='prepare' else 'none',
                log=dict(Type='local',Config={'max-size':'64k' if holder else '2m','max-file':'1','compress':'false'}))
            self.event('absent',stage['name'])
            self.event('create',key)
            self.event('owned',[key,cid,self.owner,digest(encoded(stage)),hosted.created(self.inspect(key))])
            self.event('start',key)
            if holder:
                stage['live'] = [1,'start']
                self.event('mounted',stage['live'])
                self.space('initial')
                self.record['pack'] = [7,h]
                continue
            stage['attempted'] = True
            code = status if key == 'work' else 0
            if key == 'work':
                stage['launched'] = start+6.25
                stage['elapsed_ns'] = 3_000_000_000
            if code:
                if workload:
                    stage['output'] = h
                else:
                    stage['start_check'] = 'exited'
                self.fail(code, 'workload' if workload else 'command exit '+str(code))
            stage_finish = stage['launched']+3 if key == 'work' else start+2*i+1
            stage.update(code=code,peak_error=False,finished=stage_finish,
                         closed=dict(pid=0,exit=code,running=False,oom=False))
            self.event('exited',[key,cid,code])
            if key == 'work':
                # Backdate through start. Keep the actual error just before
                # exit, inside even the shortest negative interval.
                for event in self.record['events']:
                    event[0] -= 4_000_000_000
                    if event[1:] == ['start','work']:
                        break
                if code:
                    self.record['events'][-2][0] = self.record['events'][-1][0]-1
                work_ticks(self.record,4_000_000_000)
            if not code:
                stage.update(output=h,pressure=[1,2,0,0,0,0,1,2,1,1])
            if key == 'init':
                self.space('initialized')
                self.record['uv'] = h
            if key == 'prepare':
                stage['tools'] = {k:digest(Path(k).read_bytes()) for k in ('uv.lock','web/package-lock.json')}
                stage['tools'].update({'web/dist/index.html':h,'.venv/bin/python':h,'/usr/local/bin/node':h})
                self.space('prepared')
                self.record['prework_seconds'] = 1500-5.5
        if 'prepare' in self.record['stages']:
            self.record['stages']['prepare']['tools']['.venv/bin/python'] = digest(b'prefix')

    def initialize_files(self, sentinel: bool, *, initialized: bool = False) -> None:
        if initialized or 'init' in self.ids:
            (self.scratch.parent/'source').mkdir()
            (self.scratch.parent/'source-sentinel').write_bytes(self.sha.encode())
        if sentinel:
            self.files['evidence-sentinel'] = self.sha.encode()
            (self.root/'evidence'/'evidence-sentinel').write_bytes(self.sha.encode())

    def inspect(self, key: str) -> dict:
        assert (self.root / self.ids[key]).is_file()
        if key == 'holder' and self.phase == 'dispose':
            self.disposal_calls.append(('inspect',self.ids[key]))
            if self.disposal_fault == 'inspect':
                raise OSError('holder inspection')
        if not any(e[1:] == ['start',key] for e in self.record['events']):
            return dict(Status='created',Running=False,Pid=0)
        running = (key == 'holder' and self.running) or (key == 'work' and self.fault == 'stop')
        code = self.record['stages'][key].get('code',0)
        if key == 'holder' and not running and self.disposal_fault == 'holder name':
            code = 143
        return dict(Status='running' if running else 'exited', Running=running, Pid=int(running),
                    StartedAt='start', ExitCode=code, OOMKilled=False, Error='')

    def dispose(self) -> None:
        if self.disposal_fault != 'checkout':
            return super().dispose()

        def checkout(sha: str) -> str:
            tree = work.clean(sha)
            if self.phase == 'dispose':
                self.disposal_calls.append(('checkout',sha))
                raise OSError('final checkout')
            return tree

        with patch.object(hosted,'clean',checkout):
            super().dispose()

    def binary(self, path: str, cap: int) -> bytes:
        self.copied = True
        name = Path(path).name
        if name == 'manifest.json':
            return work.read(self.scratch/name)
        if path.startswith('/scratch/naming-tests/'):
            raw = work.read(self.scratch/path.removeprefix('/scratch/naming-tests/'), cap)
            return raw.replace(b'tests=', b'testy=') if self.fault == 'raw' else raw
        value = self.files[name]
        assert len(value) <= cap
        if self.fault == 'digest' and name == 'result.json':
            return value[:-1] + b'!'
        return value

    def docker(self, *args: str, **kwargs: object) -> str:
        if self.phase == 'dispose':
            self.disposal_calls.append(args)
            if args[0] == 'stop' and self.disposal_fault == 'stop':
                raise OSError('holder stop')
            if args[1] == 'ls' and self.disposal_fault and self.disposal_fault == {
                'id='+self.ids['holder']:'holder ID', f'name=^/?{self.tag}-holder$':'holder name',
                f'name=^/?{self.tag}-scratch$':'scratch', f'name=^/?{self.tag}-evidence$':'evidence',
            }.get(args[-1]):
                raise OSError('late listing')
        if args[0] == 'exec':
            assert self.running and args[1] == self.ids['holder']
            if args[4] == hosted.SPACE:
                return '[[3000000000,80000],[16000000,200]]'
            if args[4] == hosted.PRESSURE:
                if self.copied and self.fault == 'pressure':
                    return '[1,2,0,0,1,1,1,2,1,1]'
                return '[1,2,0,0,0,0,1,2,1,1]'
            if args[4] == hosted.RAW_PREFIX:
                return json.dumps([sorted(p.name for p in self.scratch.glob('*.xml')),
                                   sorted(p.parent.name for p in (self.scratch/'stages').glob('*/wait.json'))])
            assert args[4] == hosted.INVENTORY
            if args[8]:
                # Use the holder program on private mounts. Map only the mount
                # paths and container UID to this unprivileged file transport.
                self.inventory_reads += 1
                script = args[4].replace("'/scratch", "'./scratch").replace("'/evidence", "'./evidence")
                script = script.replace('s.uid!==1000', 's.uid!==process.getuid()')
                return subprocess.check_output(['node','-e',script,*args[5:]],cwd=self.root,
                                               timeout=10,stderr=subprocess.PIPE,text=True)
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


def work_ticks(record: dict, span: int) -> None:
    start, = (e for e in record['events'] if e[1:] == ['start','work'])
    exited, = (t for t,a,k in record['events'] if a == 'exited' and k[0] == 'work')
    start[0] = exited - span


def reject(call: Callable, *args: object) -> None:
    try:
        call(*args)
    except (ValueError, AssertionError):
        return
    raise AssertionError('unexpected admission')


def workspace_controls(instructions: bytes, packages: dict) -> None:
    # Only detached data, never write through either managed tree.
    from copy import deepcopy
    good = {'AGENTS.md':instructions, 'CLAUDE.md':'AGENTS.md',
            '.agents':deepcopy(packages), '.claude':deepcopy(packages)}
    for fault in ('missing','agent','link','both','one','version','package','target','extra'):
        changed = deepcopy(good)
        if fault == 'missing':
            changed['AGENTS.md'] = None
        elif fault == 'agent':
            changed['AGENTS.md'] = b'# Agent: someone_else\n'
        elif fault == 'link':
            changed['CLAUDE.md'] = './AGENTS.md'
        elif fault in ('both','one'):
            del changed['.agents']['jobs']
            if fault == 'both':
                del changed['.claude']['jobs']
        elif fault == 'extra':
            changed['.claude']['extra'] = changed['.claude']['jobs']
        else:
            changed['.claude']['jobs'][fault] = 'changed'
        reject(work.workspace_inventory, changed, instructions, packages)
        work.workspace_inventory(good, instructions, packages)


def driver_controls() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        detached = Path(tmp)/'retired'
        reject(work.enrolled_instructions, detached)
        assert not detached.exists()
        detached.mkdir()
        (detached/'AGENTS.md').write_bytes(b'Synthetic worker.')
        (detached/'CLAUDE.md').symlink_to('AGENTS.md')
        assert work.enrolled_instructions(detached) == b'Synthetic worker.'
        print('detached missing enrollment refused before creation, restored instruction pair')
    workspace_controls(b'# Agent: manager\n', {'jobs':dict(version='system',package='bytes',target='../store')})
    print('detached instruction, link, symmetric and unilateral package faults refused and restored')
    sample = [1,2,0,0,0,0,1,2,1,1]
    for index, value in ((1,64*hosted.MIB),(4,1),(5,1),(7,17),(9,0)):
        altered = sample.copy()
        altered[index] = value
        reject(hosted.pressure, altered, True)
        hosted.pressure(sample, True)
    with tempfile.TemporaryDirectory() as tmp, patch.object(work,'ROOT',Path(tmp)):
        base = Path(tmp)/'history'
        base.mkdir()
        (base/'sealed').write_bytes(b'original')
        before = work.capacity()
        reader = base/'reader'
        reader.mkdir()
        (reader/'db').write_bytes(b'copy')
        (reader/'link').symlink_to('db')
        wal = reader/'db-wal'
        wal.write_bytes(b'wal')
        after = work.capacity()
        assert after[0] == before[0]+4 and after[1] >= before[1]+4*4096
        with wal.open('rb') as live:
            wal.unlink()
            assert not live.closed and work.capacity()==after
        assert work.capacity()[0]==after[0]-1
        wal.write_bytes(b'wal')
        assert work.capacity()==after
    print('retained copies, working link, WAL and open unlinked pages counted')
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


def prefixes() -> dict:
    sha = git('rev-parse', 'HEAD')
    tree = git('rev-parse', sha+'^{tree}')
    h = digest(b'prefix')
    # File-only observations. No credential, delivery or lifetime authority.
    files = {'evidence-sentinel': sha.encode()}
    stages = []
    attempts = [dict(thread='THR-001', start=i+1, end=2*i+1, link=digest(bytes([i])),
                     status='consumed', reply=2*i+2, body=digest(bytes([i+2]))) for i in range(2)]
    def check(code: int, phase: str, attempt: dict | None) -> dict:
        payload = dict(files)
        payload['result.json'] = encoded(dict(sha=sha, tree=tree, stages=stages, exit=code, closed=True,
                                              missing=NODES[len(stages):]))
        if code:
            payload['failure.json'] = encoded(dict(phase=phase,ordinal=len(stages)+1,exit=code,
                attempt=attempt,faults=['validation'] if attempt is None else [],xml=False,last_good=digest(encoded(stages[-1])) if stages else None,
                missing=[n+ext for n in NODES[len(stages):] for ext in ('.xml','.json')],
                unattempted=NODES[len(stages)+int(attempt is not None):]))
            if phase == 'wait':
                payload['failure.json'] = encoded(json.loads(payload['failure.json']) | dict(wait_ns=1_000_000_000))
            reject(work.verify, {k:v for k,v in payload.items() if k != 'failure.json'}, sha, code, tree)
        reject(work.verify, dict(payload, extra=b'x'), sha, code, tree)
        reject(work.verify, payload, sha, 19 if code == 125 else 125, tree)
        work.verify(payload, sha, code, tree)
        return payload

    for i, node in enumerate(NODES):
        check(125, 'before', None)
        check(19, 'wait', dict(pid=i+2, start=i+1, exit=19))
        raw = junit(node, 0)
        for changed in (raw.replace(b'tests="1"', b'tests="2"'), raw.replace(b'skipped="0"', b'skipped="1"'),
                        raw.replace(node.encode(), b'wrong'), b'<!DOCTYPE x>'+raw, raw + b' ' * 1048576):
            reject(work.raw_case, changed, node, 0)
        assert not work.raw_case(raw, node, 0)
        assert work.raw_case(junit(node, 19, True), node, 19)
        files[node+'.xml'] = raw
        stages.append(dict(node=MODULE+'::'+node, ordinal=i+1, seconds=1, pid=i+2, start=i+1,
                           exit=0, python=h, log_bytes=6, log_sha256=h, xml_sha256=digest(raw),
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
    check(125, 'post', None)
    complete = check(0, '', None)
    print('raw identity, count, skip, declaration, size, error and complete/before/wait/post prefixes')
    return complete


def interfaces(root: Path, full: dict) -> None:
    sha = git('rev-parse','HEAD')
    authority = dict(objective='qualification',run=1,job=2,attempt=1,source=sha,candidate=sha,
                     source_tree=git('rev-parse',sha+'^{tree}'),candidate_tree=git('rev-parse',sha+'^{tree}'),
                     admission='3'*64,tools='4'*64)
    roles = 'before absent returned edited task complete cancelled eligible spent order web-v1 delivery'.split()
    operations = ('capture-before reject-two return-two Willow-retire-Rowan task-Sam-Cedar '
                  'finished cancelled hold-first retry-hold mixed-order five-renames queued-2-3').split()
    specimens = [[role,['alpha'] if i<5 else ['scratch'] if i<10 else ['alpha','beta'],operations[i]]
                 for i,role in enumerate(roles)]
    vectors = {
        'qualification':[('S-produce-qualification','test_v1_source'),('S-boot','test_v1_reader')],
        'feature':[('S-produce-transfer','test_v1_source'),('C','test_delivery_fresh'),
                   ('C','test_delivery_upgraded'),('C','test_real_input'),('S-diagnostic','test_v1_reader')]}
    builds,inputs = {},{}
    for key in ('source','candidate'):
        project = root/key
        (project/'web/dist').mkdir(parents=True)
        (project/'web/dist/index.html').write_bytes(key.encode())
        builds[key] = digest(encoded([['index.html',digest(key.encode())]]))
        inputs[key] = {}
        for name in ('uv.lock','web/package-lock.json','tests/helpers/identity_rename/legacy-pending-v1.json.xz',
                     'scripts/fixtures/workflow-pin-history.json.xz'):
            path = project/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes((key+name).encode())
            inputs[key][name] = digest((key+name).encode())
    # The negative return uses only the authenticated, unchanged v1 image.
    cuts = work.pending_files(work.read(work.PENDING))
    image = cuts['returned'][1]['db']
    assert work.SOURCE_ROOT == Path('/source') and work.CANDIDATE_ROOT == Path('/scratch/candidate')
    projects = {Path('/source'):root/'source', Path('/scratch/candidate'):root/'candidate'}
    local_inputs, local_build = work.inputs, work.build_identity
    def locks(path):
        return local_inputs(projects[path])
    def build(path):
        assert path.parts[-2:] == ('web','dist')
        return local_build(projects[path.parent.parent]/'web/dist')
    logical = {}
    for name in ('before','absent','returned'):
        db = root/(name+'.db')
        db.write_bytes(cuts[name][1]['db'])
        logical[name] = digest(encoded({k:digest(work.frame(v)) for k,v in work.immutable(db).items()}))

    for objective,vector in vectors.items():
        fields = authority if objective=='qualification' else dict(authority,objective=objective,
            candidate='5'*40,candidate_tree='6'*40)
        base = root/objective
        (base/'stages').mkdir(parents=True)
        (base/'authority.json').write_bytes(encoded(fields))
        prior = fields['admission']
        home = base/'expired'
        seals, observations, roots = [], [], {}
        for index,(name,orgs,operation) in enumerate(specimens):
            folder = base if name=='delivery' else base/'web' if name=='web-v1' else base/'history'/name
            sealed = roots[name] = folder/'sealed'
            physical, rows = {}, {}
            for offset,slug in enumerate(orgs):
                # Inert SQLite images exercise byte custody, never a workflow boot.
                cut = ('before','absent','returned')[(index+offset)%3]
                data = cuts[cut][1]['db']
                db = sealed/'runtime/orgs'/slug/'happyranch.db'
                db.parent.mkdir(parents=True)
                db.write_bytes(data)
                physical[slug], rows[slug] = digest(data),logical[cut]
            observations.append([name,operation,physical,rows])
            tree = work.inventory(sealed)
            seals.append([name,dict(tree=digest(encoded(tree)),orgs=rows)])
        witnessed = encoded(observations)
        (base/'observations.json').write_bytes(witnessed)
        transfer = encoded(dict(parent=str(home),tree=tree,seals=seals,thread='THR-001',bodies=['a','b'],queued='q'))
        (base/'handoff.json').write_bytes(transfer)
        source = json.loads(full['test_v1_source.json'])
        source.update(parent=digest(str(home).encode()),handoff=digest(transfer),seal=digest(encoded(tree)))
        (base/'source.json').write_bytes(encoded(source))
        with patch.object(work,'ROOT',base), patch.object(work,'inputs',locks), \
                patch.object(work,'build_identity',build), patch.object(Path,'cwd',return_value=Path('/source')):
            for i,(role,node) in enumerate(vector,1):
                directory = base/'stages'/f'{i:02d}'
                directory.mkdir()
                seal = None if i==1 else digest(transfer)
                key = 'candidate' if role=='C' else 'source'
                row = dict(fields,version=1,ordinal=i,role=role,node=node,root=key,roles=roles,previous=prior,
                           handoff=seal,specimens=digest(encoded(specimens)),inputs=digest(encoded(inputs[key])),
                           build=builds[key],output='return' if i==4 else node)
                expected = dict(descriptor=digest(encoded(row)),specimens=specimens,inputs=inputs[key],
                                build=builds[key],previous=prior,tools=fields['tools'])
                for change in (dict(ordinal=True),dict(previous='0'*64),dict(extra=True),dict(role='other'),
                               dict(roles=roles[::-1]),dict(root='bad'),dict(node='test_injected')):
                    reject(work.resolve_stage,encoded(row|change),fields,i,prior,seal)
                assert work.resolve_stage(encoded(row),fields,i,prior,seal) == role
                (directory/'descriptor.json').write_bytes(encoded(row))
                (directory/'expected.json').write_bytes(encoded(expected))
                if i == len(vector):
                    break
                if i==1:
                    assert work.enter(node,sha) == role
                else:
                    (directory/'once').write_bytes(expected['descriptor'].encode())
                wait = dict(pid=i+2,start=i,exit=0)
                (directory/'wait.json').write_bytes(encoded(wait))
                (directory/'parent.log').write_bytes(node.encode())
                xml = junit(node,0)
                (base/(node+'.xml')).write_bytes(xml)
                if i==1:
                    outcome = source
                else:
                    certificate = None
                    if i==4:
                        cert = encoded(dict.fromkeys(('v1','v2','twin'),digest(image)))
                        (directory/'return.json').write_bytes(cert)
                        certificate = digest(cert)
                    expired = base/('expired-'+str(i))
                    (directory/'parent.json').write_bytes(encoded(dict(root=str(expired))))
                    outcome = dict(node=node,descriptor=expected['descriptor'],handoff=digest(transfer),
                                   parent=digest(str(expired).encode()),
                                   build=builds[key],certificate=certificate)
                    (directory/'outcome.json').write_bytes(encoded(outcome))
                completed = encoded(dict(descriptor=expected['descriptor'],handoff=digest(transfer),wait=wait,
                    xml=digest(xml),log=digest(node.encode()),outcome=digest(encoded(outcome)),
                    build=builds[key],inputs=digest(encoded(expected))))
                (directory/'receipt.json').write_bytes(completed)
                prior = digest(completed)
                (base/f'closed-{i:02d}.json').write_bytes(encoded(dict(receipt=prior,wait=wait,
                                                         handoff=digest(transfer),closed=True,ordinal=i,observations=digest(witnessed))))
            if objective=='feature':
                for name in ('v1','v2','twin'):
                    (directory/(name+'.db')).write_bytes(image)
            # Refresh the producer's own tree hashes. Entry must reject at the
            # physical check, before a stale predecessor receipt could explain it.
            first, second = roots['before'], roots['absent']
            org = first/'runtime/orgs/alpha'
            db = org/'happyranch.db'
            other = second/'runtime/orgs/alpha/happyranch.db'
            original, alternate = db.read_bytes(),other.read_bytes()
            for fault in ('empty','missing','extra','swap'):
                if fault == 'empty':
                    (first/'runtime').rename(base/'saved')
                elif fault == 'missing':
                    db.unlink()
                elif fault == 'extra':
                    (org.parent/'beta').mkdir()
                else:
                    db.write_bytes(alternate)
                    other.write_bytes(original)
                changed = json.loads(transfer)
                for index,folder in enumerate((first,second)):
                    changed['seals'][index][1]['tree'] = digest(encoded(work.inventory(folder)))
                if fault == 'swap':
                    left,right = [pair[1] for pair in changed['seals'][:2]]
                    left['orgs'],right['orgs'] = right['orgs'],left['orgs']
                (base/'handoff.json').write_bytes(encoded(changed))
                with patch.object(work.sqlite3,'connect',side_effect=AssertionError('premature open')):
                    try:
                        work.enter(node,sha)
                    except ValueError as error:
                        assert error.args == (('closed specimen binding',) if fault=='swap' else
                            ('specimen databases' if fault=='missing' else 'specimen orgs','before'))
                    else:
                        raise AssertionError('invalid inventory admitted')
                assert not (directory/'once').exists()
                if fault == 'empty':
                    (base/'saved').rename(first/'runtime')
                elif fault == 'extra':
                    (org.parent/'beta').rmdir()
                else:
                    db.write_bytes(original)
                    other.write_bytes(alternate)
                (base/'handoff.json').write_bytes(transfer)
                assert work.sealed_inputs() == (digest(transfer),source['parent'])
            closure_path = base/'closed-01.json'
            original = closure_path.read_bytes()
            closure_path.write_bytes(encoded(dict(json.loads(original),observations='0'*64)))
            try:
                work.enter(node,sha)
            except ValueError as error:
                assert error.args == ('controller specimen binding',)
            else:
                raise AssertionError('unbound observations')
            assert not (directory/'once').exists()
            closure_path.write_bytes(original)
            print(objective, 'literal roots, 12 roles/14 DBs, empty/missing/extra/swapped/closure refusals and restoration')
            predecessor = directory.parent/f'{i-1:02d}'
            for path in [base/'closed-01.json',predecessor/'receipt.json',predecessor/'wait.json',
                         predecessor/'expected.json',predecessor/'parent.log',base/(vector[-2][1]+'.xml'),
                         root/'source/web/dist/index.html',root/'source/uv.lock',base/'handoff.json',*(
                         [predecessor/'parent.json',predecessor/'outcome.json',predecessor/'return.json',directory/'twin.db',
                          root/'candidate/web/dist/index.html',root/'candidate/uv.lock'] if objective=='feature' else [])]:
                original = path.read_bytes()
                path.unlink()
                try:
                    work.enter(node,sha)
                except FileNotFoundError as error:
                    assert error.filename == str(path)
                else:
                    raise AssertionError('missing predecessor admitted')
                path.write_bytes(original+b' ')
                reject(work.enter,node,sha)
                path.write_bytes(original)
                assert not (directory/'once').exists()
            if objective=='feature':
                cert_path = predecessor/'return.json'
                outcome_path = predecessor/'outcome.json'
                receipt_path = predecessor/'receipt.json'
                saved = {p:p.read_bytes() for p in (cert_path,outcome_path,receipt_path,directory/'v1.db')}
                (directory/'v1.db').write_bytes(b'stale')
                cert_path.write_bytes(encoded(dict(json.loads(cert),v1=digest(b'stale'))))
                outcome_path.write_bytes(encoded(dict(outcome,certificate=digest(cert_path.read_bytes()))))
                receipt_path.write_bytes(encoded(dict(json.loads(completed),outcome=digest(outcome_path.read_bytes()))))
                reject(work.enter,node,sha)
                for path,raw in saved.items():
                    path.write_bytes(raw)
            assert work.enter(node,sha) == role
            assert (directory/'once').read_bytes() == digest(encoded(row)).encode()
            if objective=='feature':
                with patch.object(work,'diagnostic_version',wraps=work.diagnostic_version) as observed:
                    try:
                        work.diagnostic_inputs()
                    except ValueError as error:
                        assert error.args == ('diagnostic version',)
                    else:
                        raise AssertionError('v1 substitution admitted')
                    assert [c.args for c in observed.call_args_list] == [
                        (directory/'v1.db',1),(directory/'v2.db',2)]
                assert all((directory/(n+'.db')).read_bytes()==image for n in ('v1','v2','twin'))
                print('authenticated v1 positive, v1 substitute refused at v2 marker, no twin open')
    reject(work.descriptor,dict(authority,objective='feature'),1,authority['admission'],None)
    print('independent two/five entry, missing and substituted waits, logs, XML, builds, outcomes, rehashed stale certificate refused and restored')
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
    # Keep the previous reviewed main as a refusal even in a depth-one job.
    previous = {
        'runtime': 'bd7ace28a47aa35dd206cebb494c6f63275c5521',
        'cli': 'c2379c57f73d1bc750765f0a133ae3ca2febea59',
        'web': 'afe6bceb188e477456b789ef5a2bef82d366eddf',
        'runtime/skills/bundled': '6c3420fcf04eb87bf80423bb32648ab9b0060f34',
    }
    denied('runtime', check, pins=actual | previous)
    for path, oid in previous.items():
        denied(path, check, pins=actual | {path: oid})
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
    started = op.admission['started']
    admission = dict(run=1, job=2, runner=3, group='GitHub Actions', labels=['ubuntu-24.04'],
        attempt=1, started=started, deadline=started+1620, sha=op.sha, tree=op.tree, branch='task/control',
        workflow=hosted.WORKFLOW, workflow_id=4, workflow_digest=digest(Path(hosted.WORKFLOW).read_bytes()),
        selection='identity-rename')
    (out / 'admission.json').write_bytes(encoded(admission))
    data = b'x'*12079
    (out / 'local.go').write_bytes(data)
    op.record.update(engine='28.0.4',driver=digest(data),driver_bytes=len(data),
                     deadline=admission['deadline'])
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
        def check(record: dict, code: int | None = None, directory: Path = out) -> None:
            (directory/'operation.json').write_bytes(encoded(record))
            if code is None:
                reject(hosted.downloaded,directory,op.sha,1)
            else:
                assert hosted.downloaded(directory,op.sha,1) == code

        moved = json.loads(encoded(op.record))
        events = moved['events']
        error = events.pop(next(i for i,e in enumerate(events) if e[1]=='error'))
        error[0] = events[-1][0]+1
        events.append(error)
        check(moved)
        for field,value in ((0,'dispose'),(2,'command exit 125'),(2,'workload')):
            wrong = json.loads(encoded(op.record))
            wrong['errors'][0][field] = value
            next(e for e in wrong['events'] if e[1]=='error')[2][field] = value
            check(wrong)
        workload = json.loads(encoded(op.record))
        del workload['stages']['work']['start_check']
        workload['stages']['work']['output'] = digest(b'control')
        workload['errors'][0][2] = 'workload'
        next(e for e in workload['events'] if e[1]=='error')[2][2] = 'workload'
        check(workload,19)
        check(op.record,19)
        print('late error, dispose relabel and command status mismatch refused, restored 19')

        # R90's complete two-parent cut. Construct from the raw fixture, not
        # the operation's exported failure or its projections.
        full = prefixes()
        for name, raw in full.items():
            (out/'verified'/name).write_bytes(raw)
        (out/'verified/failure.json').unlink()
        good = json.loads(encoded(op.record))
        good.update(status=0,errors=[],inventory={k:[len(v),digest(v)] for k,v in full.items()},
                    waits=[dict(pid=i+2,start=i+1,exit=0) for i in range(2)],
                    raw=[[len(full[n+'.xml']),digest(full[n+'.xml'])] for n in NODES])
        stage = good['stages']['work']
        del stage['start_check']
        stage.update(code=0,output=digest(b'control'),pressure=[1,2,0,0,0,0,1,2,1,1])
        stage['closed']['exit'] = 0
        good['events'] = [event for event in good['events'] if event[1]!='error']
        for _, action, value in good['events']:
            if action == 'exited' and value[0] == 'work':
                value[2] = 0
        good['stages']['prepare']['tools']['.venv/bin/python'] = digest(b'prefix')
        check(good,0)
        for start,launch,end,seconds in ((720,720,1500,780),(900,900,1550,780),(6,6.25,9.25,780),(6,6.25,9.25,1496),
                                         (6,721,724,1494.5),(720,720,1501,780),(6,6.25,787,1494.5)):
            altered = json.loads(encoded(good))
            altered.update(prework_seconds=seconds,observed=started+1600)
            stage = altered['stages']['work']
            stage.update(started=started+start,launched=started+launch,finished=started+end,
                         elapsed_ns=int((end-launch)*1_000_000_000))
            # Stretch the archive's enclosing interval too, so the reserve,
            # sample and wall-limit failures remain independent.
            shift = max(0, stage['elapsed_ns'] - 4_000_000_000)
            events = altered['events']
            at = next(i for i,e in enumerate(events) if e[1]=='exited' and e[2][0]=='work')
            for event in events[at:]:
                event[0] += shift
            owned = next(e for e in altered['events'] if e[1]=='owned' and e[2][0]=='work')
            owned[2][3] = digest(encoded({k:v for k,v in stage.items() if k not in
                ('code','peak_error','finished','closed','launched','elapsed_ns','output','pressure','attempted')}))
            check(altered, 0 if end == 1500 else None)
        check(good,0)
        print('rehashed late work, impossible samples, launch, reserve and duration refused, restored 0')
        for key in ('pull','start','mounted','closed','sample','absent-id'):
            events = list(good['events'])
            events.pop(next(i for i,e in enumerate(events) if e[1]==key))
            check(good | dict(events=events))
        events = [e for e in good['events'] if e[1]!='exported']
        check(good | dict(events=events+[[events[-1][0]+1,'exported','work']]))
        check(good | dict(engine='28.0.4-dev'))
        check(good | dict(owner=op.tag+'-'+'0'*32))
        check(good | dict(post_export=[[1,1],[1,1]]))
        check(good,0)

        early = op.root/'early'
        early.mkdir()
        (early/'admission.json').write_bytes(encoded(admission))
        stopped = dict(sha=op.sha,admission=digest(encoded(admission)),deadline=admission['deadline'],image=hosted.IMAGE,owner=op.owner,
            volumes=op.volumes,containers={},storage={},stages={},events=[],uncertain=[],removed=[],
            unverified_absence=list(op.volumes.values()),status=125,observed=time.time(),
            errors=[['acquisition',125,'ValueError']],phase='closure',engine='wrong')
        stopped['events'] = [[1,'error',stopped['errors'][0]]]
        check(stopped,125,early)
        for key in ('pack','uv','prepared'):
            check(stopped | {key:good[key]},None,early)
        check(stopped,125,early)
        (early/'local.go').write_bytes(data)
        pulled = stopped | dict(engine='28.0.4',driver=digest(data),driver_bytes=len(data),
            ram=8192<<20,events=[[1,'pull','image']],status=19,errors=[['acquisition',19,'command exit 19']])
        pulled['events'].append([2,'error',pulled['errors'][0]])
        check(pulled,19,early)
        check(pulled | dict(phase='dispose',events=pulled['events']+[[3,'remove','work']]),None,early)
        check(pulled,19,early)
        print('R90 pull/start/mount/closure/sample, late export, engine, owner, space, early fields and unowned removal refused, 0/125/19 restored')
    print('archive hash, recomputed altered driver, receipt, waits, storage, removals, ID absence, restored failed prefix')


def retained(op: Resources, count: int = 6) -> None:
    names = {*op.ids.values(),*op.volumes.values()}
    assert len(names) == count and all((op.root/name).is_file() for name in names)
    assert op.running and not op.record['removed']
    assert not any(e[1]=='remove' for e in op.record['events'])


def disposal_controls(op: Resources, out: Path, errors: list) -> None:
    """Compare transport calls and stand-ins before challenging a separate download."""
    cut = op.disposal_fault
    record = op.record
    assert record['phase'] == 'dispose' and record['errors'] == errors + [['dispose',125,'OSError']]
    status = errors[0][1] if errors else 125
    assert record['status'] == status and record['deadline'] == op.admission['started']+1620
    payloads = list(op.ids)[1:]
    keys = [*payloads,'holder','scratch','evidence']
    names = [op.tag+'-'+key for key in keys]
    resources = [op.ids[k] for k in [*payloads,'holder']] + names[-2:]
    count = len(payloads) + {'stop':0,'inspect':0,'holder ID':0,'holder name':0,
                             'scratch':1,'evidence':2,'checkout':3}[cut]
    attempts = count + int(cut in ('holder ID','holder name','scratch','evidence'))
    assert record['removed'] == resources[:count]
    assert record['unverified_absence'] == resources[count:]
    assert [v for v in resources if (op.root/v).is_file()] == resources[attempts:]
    assert op.running == (cut == 'stop')
    calls = []
    for key in [*payloads,'holder']:
        cid = op.ids[key]
        if key == 'holder':
            calls.append(('stop','--time=2',cid))
            if cut == 'stop':
                break
            calls.append(('inspect',cid))
            if cut == 'inspect':
                break
        calls.extend([('rm',cid),('container','ls','-aq','--no-trunc','--filter','id='+cid)])
        if key == 'holder' and cut == 'holder ID':
            break
        calls.append(('container','ls','-aq','--filter',f'name=^/?{op.tag}-{key}$'))
    for name in names[len(op.ids):attempts]:
        calls.extend([('volume','inspect',name),('volume','rm',name),
                      ('volume','ls','-q','--filter',f'name=^/?{name}$')])
    if cut == 'checkout':
        calls.append(('checkout',op.sha))
    assert op.disposal_calls == calls, (cut,op.disposal_calls,calls)
    events = [e[1:] for e in record['events']]
    events = events[events.index(['remove',keys[0]]):]
    assert [v for a,v in events if a=='remove'] == keys[:min(count+1,len(keys))]
    ids_seen = len(payloads) + int(cut not in ('stop','inspect','holder ID'))
    assert [v for a,v in events if a=='absent-id'] == resources[:ids_seen]
    assert [v for a,v in events if a=='absent'] == names[:count]

    holder_download(op,out,status)
    print(op.fault,payloads,cut,record['errors'],'confirmed',count,'of',len(keys),'rm',attempts,
          'unverified',len(keys)-count,'download',status)


def holder_download(op: Resources, out: Path, status: int) -> None:
    cut = op.disposal_fault
    copy = shutil.copytree(out,op.root/'disposal-download')
    path = copy/'operation.json'
    original = path.read_bytes()
    assert original == encoded(op.record) and hosted.downloaded(copy,op.sha,1) == status

    def refuse(changed: dict, reason: str) -> None:
        path.write_bytes(encoded(changed))
        try:
            result = hosted.downloaded(copy,op.sha,1)
        except AssertionError as exc:
            assert str(exc) == reason, (cut,exc)
        else:
            raise AssertionError((cut,reason,'accepted',result))
        path.write_bytes(original)
        assert path.read_bytes() == original and hosted.downloaded(copy,op.sha,1) == status
        print(cut or 'disposed',reason,'refused, restored',status)

    holder = op.record['stages']['holder']
    if cut in ('stop','inspect'):
        assert 'closed' not in holder
        changed = json.loads(original)
        journal = changed['events']
        journal.insert(-1,[journal[-2][0]+1,'absent-id',op.ids['holder']])
        refuse(changed,'missing holder stop')
    else:
        facts = dict(pid=0,running=False,exit=143 if cut == 'holder name' else 0,oom=False)
        assert encoded(holder['closed']) == encoded(facts)
        if cut != 'holder ID':
            changed = json.loads(original)
            del changed['stages']['holder']['closed']
            refuse(changed,'missing holder stop')
        if cut == 'holder name':
            for field,value in (('exit',False),('exit',1),('pid',False),('pid',1),('running',0),('oom',True)):
                changed = json.loads(original)
                changed['stages']['holder']['closed'][field] = value
                refuse(changed,'invalid holder stop')


def unstarted_controls(root: Path, fault: str, key: str = 'work') -> None:
    """Exercise launch through main, with only the selected payload still created."""
    command = [key,19,'command exit 19']
    stopped = [key,125,'AssertionError']
    timeout = [key,124,'timeout']
    storage = [key,125,'OSError']
    lost = [key,125,'RuntimeError']
    interrupted = [key,125,'InterruptedError']
    term = [[key,143,'signal'],interrupted]
    interrupt = [[key,130,'signal'],interrupted]
    errors = {
        'start command':[command,stopped], 'start timeout':[timeout],
        'lost create':[timeout,lost], 'lost command':[[key,125,'command exit 125'],lost],
        'lost interrupted':[timeout,*term], 'lost storage':[timeout,storage],
        'crossing':[timeout], 'boundary':[timeout],
        'owned interrupt':term, 'intent interrupt':interrupt, 'inspect interrupt':[command,*term],
        'owned storage':[storage], 'intent storage':[storage], 'command storage':[command,storage],
    }[fault]
    recovered = fault.startswith('lost')
    intent = not recovered and not fault.startswith('owned')
    attempted = fault in ('start command','start timeout','boundary','inspect interrupt','command storage')
    status = errors[0][1]
    cid = digest(key.encode())
    handlers = {}
    script, seconds = {'init':(hosted.INIT,60), 'prepare':(hosted.COMMON+hosted.SETUP,600),
                       'work':(hosted.COMMON+hosted.WORK,780)}[key]
    sentinel = key != 'init'

    # Keep the real inspector when main's constructor is replaced below.
    inspect_container = hosted.Operation.inspect

    class Created(Resources):
        def execute(self) -> None:
            self.launch(key,script,seconds,None if key == 'work' else b'input')

        def event(self, action: str, value: object) -> None:
            super().event(action,value)
            if action == 'owned' and value[0] == key:
                if fault in ('crossing','boundary'):
                    self.clock = self.admission['started'] + (721 if fault == 'crossing' else 720)
                if fault in ('owned interrupt','lost interrupted'):
                    handlers[15](15,None)
            if action == 'start' and value == key and fault == 'intent interrupt':
                handlers[2](2,None)

        def persist(self) -> None:
            events = self.record['events']
            if events and self.phase == key:
                _,action,value = events[-1]
                if ((action == 'owned' and fault in ('lost storage','owned storage')) or
                        (action == 'start' and fault == 'intent storage') or
                        (action == 'error' and value == command and fault == 'command storage')):
                    raise OSError
            super().persist()

        def docker(self, *args: str, **options: object) -> str:
            if self.phase == key and args[:2] == ('container','ls'):
                if '--no-trunc' in args:
                    self.calls.append('lookup')
                    assert args == ('container','ls','-aq','--no-trunc','--filter',
                                    f'name=^/{self.tag}-{key}$','--filter','label=owner='+self.owner)
                    return cid
                self.calls.append('listing')
                assert args == ('container','ls','-aq','--filter',f'name=^/?{self.tag}-{key}$')
            if args[0] == 'create':
                self.calls.append('create')
                assert self.phase == key and args[args.index('--name')+1] == self.tag+'-'+key
                assert args[args.index('--label')+1] == 'owner='+self.owner
                self.argv = list(args[args.index(hosted.IMAGE)+1:])
                (self.root/cid).touch(exist_ok=False)
                if fault == 'lost command':
                    raise subprocess.CalledProcessError(125,['docker'])
                if recovered:
                    raise TimeoutError
                return cid
            if args[0] == 'start':
                self.calls.append('start')
                assert args == ('start','-a' if key == 'work' else '-ai',cid)
                assert options['timeout'] == seconds and attempted
                if fault in ('start command','inspect interrupt','command storage'):
                    raise subprocess.CalledProcessError(19,['docker'])
                raise subprocess.TimeoutExpired(['docker'],seconds)
            if args[0] == 'inspect':
                assert args == ('inspect',cid) and (self.root/cid).is_file()
                if self.phase == 'closure' and self.block == 'closure':
                    raise OSError
                if self.phase == key and fault == 'inspect interrupt' and 'start' in self.calls:
                    handlers[15](15,None)
                targets = ['scratch','evidence'] + ([] if key == 'init' else ['tmp','source'])
                mounts = [dict(Type='volume',RW=True,Destination='/'+name,
                               Name=self.volumes.get(name,self.volumes['scratch'])) for name in targets]
                host = dict(Init=True,Privileged=False,ReadonlyRootfs=True,CapAdd=None,CapDrop=['ALL'],
                    SecurityOpt=['no-new-privileges'],NetworkMode='bridge' if key=='prepare' else 'none',
                    Memory=3840<<20,MemorySwap=3840<<20,PidsLimit=496,NanoCpus=1950000000,ShmSize=256<<20,
                    LogConfig=dict(Type='local',Config={'max-size':'2m','max-file':'1','compress':'false'}),
                    Mounts=[dict(Source=m['Name'],Type='volume',Target=m['Destination'],
                            VolumeOptions=dict(NoCopy=True,Subpath=n if n in ('tmp','source') else ''))
                            for m,n in zip(mounts,targets)])
                state = dict(Status='created',Running=False,Pid=0)
                if self.phase == self.cut:
                    state = self.response
                return json.dumps([dict(Id=cid,Name='/'+self.tag+'-'+key,Image=self.record['image_id'],
                    Config=dict(User='1000:1000',Labels=dict(owner='other' if self.phase == key and
                        self.block == 'ownership' else self.owner),Cmd=self.argv),
                    HostConfig=host,Mounts=mounts,State=state)])
            if args[0] == 'exec' and args[4] == hosted.INVENTORY:
                if self.block == 'drift' and self.inventory_reads:
                    (self.scratch.parent/'changed').touch()
                value = super().docker(*args,**options)
                if self.block == 'stale' and self.inventory_reads == 2:
                    return self.first
                self.first = value
                return value
            if args[0] == 'rm' or args[:2] == ('volume','rm'):
                self.calls.append(('remove',args[-1]))
            if self.phase == 'dispose' and args[1] == 'ls':
                self.listings.append(args[-1])
                if self.block == 'listing' and args[-1] == 'id='+cid:
                    raise OSError
            return super().docker(*args,**options)

        def dispose(self) -> None:
            self.before = encoded(self.record)
            super().dispose()

        def export(self, code: int) -> None:
            if self.block in ('wait','xml','directory'):
                self.scratch.mkdir()
                if self.block == 'wait':
                    stage = self.scratch/'stages'/'01'
                    stage.mkdir(parents=True)
                    (stage/'wait.json').write_bytes(encoded(dict(pid=2,start=1,exit=19)))
                if self.block == 'xml':
                    (self.scratch/'test_v1_source.xml').write_bytes(junit('test_v1_source',0))
                raw = self.docker('exec',self.ids['holder'],'node','-e',hosted.RAW_PREFIX)
                assert json.loads(raw) == [['test_v1_source.xml'] if self.block == 'xml' else [],
                                           ['01'] if self.block == 'wait' else []]
            if self.block == 'link':
                self.scratch.symlink_to('missing')
            if self.block == 'unreadable':
                self.scratch.parent.chmod(0)
            if self.block == 'nonempty':
                (self.scratch.parent/'unexpected').touch()
            try:
                super().export(code)
            finally:
                if self.block == 'unreadable':
                    self.scratch.parent.chmod(0o700)

        def inspect(self, name: str) -> dict:
            if hasattr(self,'calls'):
                self.calls.append((self.phase,name))
            if name == key:
                return inspect_container(self,name)
            state = super().inspect(name)
            if self.phase == 'closure' and getattr(self,'block',None) == name:
                if name == 'holder':
                    state['Pid'] = True
                elif self.calls.count(('closure',name)) == 1:
                    state['Running'] = None
            return state

    def run(path: Path, change: Callable | None = None, reason: str = '', *, block: str = '',
            cut: str = '', response: dict | None = None, disposal: str = '') -> Created:
        path.mkdir()
        os.environ['RUNNER_TEMP'] = str(path)
        out = hosted.destination()
        out.mkdir()
        op = Created(path,fault,0,{},path,until=key)
        op.disposal_fault = disposal
        op.block, op.cut, op.response = block, cut, response
        op.listings = []
        op.initialize_files(sentinel and block != 'inventory')
        op.calls = []
        start = op.admission['started']
        op.clock = start + (719 if fault in ('crossing','boundary') else 12.51)
        (out/'admission.json').write_bytes(encoded(op.admission))
        (out/'local.go').write_bytes(b'x'*12079)
        failures = []
        finish_operation = op.finish

        def finish(code: int) -> None:
            assert code == op.record['status'] == status
            if block == 'ownership' or cut == key:
                assert op.record['errors'] == [timeout,stopped]
                assert op.record['uncertain'] == [op.tag+'-'+key]
                assert op.calls == ['listing','create','lookup',(key,key)]
                assert not any(a == 'owned' and v[0] == key for _,a,v in op.record['events'])
                finish_operation(code)
                return
            assert op.record['errors'] == errors
            stage = op.record['stages'][key]
            assert op.ids[key] == cid and not op.record['uncertain']
            assert (stage.get('recovered') == cid) == recovered
            assert any(e[1:] == ['start',key] for e in op.record['events']) == intent
            assert ('launched' in stage) == (key == 'work' and (attempted or fault == 'crossing'))
            if 'launched' in stage:
                assert stage['launched'] == op.clock
            assert stage['started'] == start + (719 if fault in ('crossing','boundary') else 12.51)
            assert ('attempted' in stage) == attempted
            assert not any(a=='exited' and v[0]==key for _,a,v in op.record['events'])
            calls = ['listing','create'] + (['lookup'] if recovered else []) + [(key,key)]
            if attempted:
                calls.append('start')
            if fault in ('start command','inspect interrupt'):
                calls.append((key,key))
            assert op.calls == calls, (fault,op.calls)
            assert not {'waits','raw'}.intersection(op.record)
            op.calls.clear()
            if change:
                change(op.record)
            try:
                finish_operation(op.record['status'])
            except AssertionError as exc:
                failures.append(str(exc))
                raise

        handlers.clear()
        with (patch.object(hosted,'ENV',{'RUNNER_TEMP':str(path)}),
              patch.object(hosted,'Operation',return_value=op),
              patch.object(hosted.signal,'signal',side_effect=handlers.__setitem__),
              patch.object(op,'finish',side_effect=finish),
              patch.object(time,'time',side_effect=lambda:op.clock)):
            returned = hosted.main()
        record = op.record
        assert returned == record['status'] == record['errors'][0][1]
        payloads = list(op.ids)[1:]
        removed = [op.ids[k] for k in [*payloads,'holder']] + list(op.volumes.values())
        listings = [v for k in [*payloads,'holder'] for v in ('id='+op.ids[k],f'name=^/?{op.tag}-{k}$')]
        listings += [f'name=^/?{name}$' for name in op.volumes.values()]
        if disposal:
            assert not failures and op.inventory_reads == 2 and not (out/'verified').exists()
            assert len(removed) == {'init':4,'prepare':5,'work':6}[key]
            disposal_controls(op,out,errors)
            return op
        if cut or block:
            assert not any(e[1:] == ['start',key] for e in record['events']) or intent
            assert not {'waits','raw'}.intersection(record) and not (out/'verified').exists()
            copy = shutil.copytree(out,path/'download')
            assert (copy/'operation.json').read_bytes() == encoded(record), (cut,block)
            if cut == 'dispose' or block == 'listing':
                count = payloads.index(key)
                listing = block == 'listing'
                assert record['phase'] == 'dispose' and op.running
                assert record['errors'] == errors+[['dispose',125,'OSError' if listing else 'AssertionError']]
                assert [e[2] for e in record['events'] if e[1]=='remove'] == payloads[:count+1]
                assert [v for a,v in op.calls if a=='remove'] == removed[:count+listing]
                assert op.listings == listings[:2*count+listing]
                assert [v for _,a,v in record['events'] if a=='absent-id'] == removed[:count]
                assert record['removed'] == removed[:count]
                assert sorted(record['unverified_absence']) == sorted(removed[count:])
                assert [v for v in removed if (path/v).is_file()] == removed[count+listing:]
                assert hosted.downloaded(copy,op.sha,1) == status
                if listing and key == 'work':
                    premature = json.loads(encoded(record))
                    premature['stages']['holder']['closed'] = dict(pid=0,running=False,exit=0,oom=False)
                    (copy/'operation.json').write_bytes(encoded(premature))
                    reject(hosted.downloaded,copy,op.sha,1)
                    (copy/'operation.json').write_bytes(encoded(record))
                    assert hosted.downloaded(copy,op.sha,1) == status
                print(key,fault,cut or block,response,'verified absent',count,'rm calls',count+listing,
                      'unverified',len(removed)-count)
                return op
            assert not op.listings and not any(c[0]=='remove' for c in op.calls)
            assert not any(c == 'start' for c in op.calls)
            retained(op,{'init':4,'prepare':5,'work':6}[key])
            assert sorted(record['unverified_absence']) == sorted(removed)
            if cut:
                assert record['phase'] == 'closure' and 'inventory' not in record
                expected = [timeout,stopped] if cut == key else errors+[['closure',125,'AssertionError']]
                assert record['errors'] == expected
                assert [v for _,a,v in record['events'] if a=='closure-failed'] == ([] if cut == key else [key])
                assert record['uncertain'] == ([op.tag+'-'+key] if cut == key else [])
                assert not any(e[1:] == ['closed',key] for e in record['events'])
                print(key,fault,cut,response,'retained',len(removed),record['errors'])
                return op
            if block in ('init','holder'):
                assert record['phase'] == 'closure' and 'inventory' not in record
                assert record['errors'] == errors+[['closure',125,'AssertionError']]
                assert record['stages']['init']['closed'] == dict(pid=0,running=False,exit=0,oom=False)
                print(key,fault,block,'contradictory inspection retained',len(removed))
                return op
            if block not in ('ownership','closure','inventory'):
                assert record['phase'] == 'export' and 'failed_export' in record
                assert 'inventory' not in record and not any(e[1]=='exported' for e in record['events'])
                assert op.files == ({'evidence-sentinel':op.sha.encode()} if sentinel else {})
                assert op.inventory_reads == (2 if block in ('drift','stale') else 1)
                error = ([125,'AssertionError'] if block in ('drift','stale') else
                         [1,'command exit 1'] if block == 'unreadable' else [94,'command exit 94'])
                assert record['errors'] == errors+[['export',*error]], record['errors']
                assert hosted.downloaded(copy,op.sha,1) == status
                print(key,fault,block,'export refused',record['errors'],'retained',len(removed))
                return op
            assert 'inventory' not in record and not (out/'verified').exists()
            assert record['phase'] == ('export' if block == 'inventory' else 'closure')
            if block != 'ownership':
                error = ['export',125,'AssertionError'] if block == 'inventory' else ['closure',125,'OSError']
                assert record['errors'] == errors+[error]
            print(key,fault,block,'unverified, all retained',returned)
            return op
        assert record['stages'][key]['unstarted'] is True
        assert record['inventory'] == ({'evidence-sentinel':[40,digest(op.sha.encode())]} if sentinel else {})
        assert 'raw' not in record and not (out/'verified').exists()
        if reason == 'unstarted work evidence':
            assert record['waits'] == [dict(pid=2,start=1,exit=19)]
        else:
            assert 'waits' not in record
        assert [v for _,a,v in record['events'] if a=='closed'] == payloads
        calls = [('closure',k) for k in payloads for _ in range(1 if k == key else 2)]
        calls += [('closure','holder')] + [('export','holder')]*5
        if change:
            assert len(failures)==1 and failures[0].startswith(reason), (fault,failures,reason)
            assert op.calls == calls
            retained(op)
        else:
            assert not failures and record['errors'] == errors, (fault,failures,record['errors'])
            calls.append(('export','holder'))
            for k in [*payloads,'holder']:
                calls.extend([('dispose',k),('remove',op.ids[k])])
            calls.extend(('remove',name) for name in op.volumes.values())
            assert op.calls == calls, (fault,op.calls)
            assert op.listings == listings and op.inventory_reads == 2
            assert record['removed'] == removed and record['unverified_absence'] == []
            assert not op.running and not any((path/name).exists() for name in removed)
            assert hosted.downloaded(shutil.copytree(out,path/'download'),op.sha,1) == status
        return op

    op = run(root/(key+fault))
    out = op.root/'download'
    original = (out/'operation.json').read_bytes()
    def refuse(label: str, reason: str, replacement: list | None = None, **fields: object) -> None:
        def change(record: dict) -> None:
            if fields:
                record['stages'][key].update(fields)
                return
            if replacement is None:
                record['waits'] = [dict(pid=2,start=1,exit=19)]
                return
            events = record['events']
            indices = [i for i,e in enumerate(events) if e[1]=='error']
            for index,value in zip(indices,replacement):
                events[index][2] = value
            for index in reversed(indices[len(replacement):]):
                events.pop(index)
            for value in replacement[len(indices):]:
                index = indices[-1]+1
                events.insert(index,[events[index-1][0]+1,'error',value])
                indices.append(index)
            record.update(errors=list(replacement),status=replacement[0][1])
        run(root/(key+fault+label),change,reason)
        record = json.loads(original)
        change(record)
        (out/'operation.json').write_bytes(encoded(record))
        try:
            hosted.downloaded(out,op.sha,1)
        except AssertionError as exc:
            assert str(exc).startswith(reason), (label,str(exc))
        else:
            raise AssertionError(label)
        (out/'operation.json').write_bytes(original)
        assert hosted.downloaded(out,op.sha,1) == status
        print(key,fault,label,'refused at removal and download',reason,'restored download',status)

    def challenge(action: str, reason: str, *, second: bool = False) -> None:
        # Use the actual pre-disposal snapshot and a separately copied download.
        # Final inspection has not happened at the first of those boundaries.
        for omit in (True,False):
            for local in (True,False):
                if local and action == 'created-removal':
                    continue
                record = json.loads(op.before if local else original)
                values = [v for _,a,v in record['events'] if a == action and (action == 'scratch' or v[0] == key)]
                value = values[int(second)]
                if omit:
                    value.pop()
                elif action == 'scratch':
                    value[2] = 'present'
                else:
                    value[-1][2] = False
                if not local:
                    (out/'operation.json').write_bytes(encoded(record))
                try:
                    if local:
                        hosted.sequence(record,1,True,False,before_removal=True)
                    else:
                        hosted.downloaded(out,op.sha,1)
                except AssertionError as exc:
                    expected = 'missing scratch observation' if action == 'scratch' and omit else reason
                    assert str(exc) == expected, (action,local,omit,str(exc))
                else:
                    raise AssertionError((action,local,omit))
            (out/'operation.json').write_bytes(original)
            hosted.sequence(json.loads(op.before),1,True,False,before_removal=True)
            assert hosted.downloaded(out,op.sha,1) == status
        print(key,fault,action,int(second)+1,'omitted/contradictory refused, restored',status)

    if fault == 'lost create':
        valid = dict(Status='created',Running=False,Pid=0)
        for cut in (key,'closure','dispose'):
            for i,response in enumerate((valid | dict(Running=None),valid | dict(Pid=False),
                                         valid | dict(Pid=0.0),dict(Status='created'),
                                         valid | dict(Running=True,Pid=81))):
                run(root/(key+cut+str(i)),cut=cut,response=response)
        run(root/(key+' listing'),block='listing')
        for block in ('directory','nonempty') if not sentinel else ('directory',):
            run(root/(key+fault+block),block=block)
        for action,where in (('owned','ownership'),('created-closure','closure'),('created-removal','removal')):
            challenge(action,'invalid '+where+' observation')
        if key != 'work':
            run(root/(key+fault+' restored'))
    if fault in ('crossing','start timeout'):
        for block in ('wait','xml','directory','link','unreadable','drift','stale'):
            run(root/(key+fault+block),block=block)
    if fault in ('lost create','crossing'):
        run(root/(key+fault+' evidence'),disposal='evidence')
        if key == 'work':
            run(root/(key+fault+' checkout'),disposal='checkout')
        if fault == 'crossing':
            for disposal in ('stop','inspect','holder ID','holder name','scratch'):
                run(root/(key+fault+disposal),disposal=disposal)
        for second in (False,True):
            challenge('scratch','invalid scratch observation',second=second)

    if key == 'work':
        if fault == 'start command':
            refuse('truncated','missing stopped assertion',[command])
            refuse('wrong second','missing stopped assertion',[command,[key,125,'ValueError']])
            refuse('missing first','expected failed start command',[stopped])
            refuse('reversed','expected failed start command',[stopped,command])
            refuse('duplicate','extra start error',[command,stopped,stopped])
        if fault == 'start timeout':
            refuse('extra assertion','extra start error',[timeout,stopped])
            refuse('future','launch outside observation',launched=op.admission['started']+710)
        if fault == 'lost create':
            for block in ('ownership','closure','inventory','init','holder'):
                run(root/(key+fault+block),block=block)
        if fault in ('lost create','lost command'):
            for name in ('JSONDecodeError','IndexError'):
                refuse(name,'work expected create command failure',[[key,125,name],lost])
            refuse('wrong return','work expected lost create return',[errors[0],stopped])
        if fault == 'crossing':
            refuse('command','expected admission timeout',[command])
            refuse('attempt','start command after admission deadline',attempted=True)
            refuse('result','unexpected unstarted payload fields',code=0)
        if fault in ('owned interrupt','intent interrupt','inspect interrupt'):
            prefix, pair = errors[:-2],errors[-2:]
            expect = 'work expected '+{'owned interrupt':'interrupted ownership',
                'intent interrupt':'interrupted start intent','inspect interrupt':'failed stopped inspection'}[fault]
            refuse('incomplete',expect,prefix+pair[:1])
            refuse('reversed',expect,prefix+pair[::-1])
            refuse('wrong phase',expect,prefix+[pair[0],['closure',125,'InterruptedError']])
            refuse('duplicate','extra start error',errors+pair)
            refuse('extra assertion','extra start error',errors+[stopped])
            refuse('misplaced',expect,prefix+[lost])
        refuse('spurious wait','unstarted work evidence')
        run(root/(key+fault+' restored'))
    print(key,fault,'local and downloaded',status,errors,'restored removals',len(op.record['removed']))


def launch_controls(root: Path, key: str) -> None:
    """Resume the file transport immediately before this stage's listing."""
    command = [key,19,'command exit 19']
    assertion = [key,125,'AssertionError']
    interrupted = [key,125,'InterruptedError']
    timeout = [key,124,'timeout']
    handlers = {}
    cid = digest(key.encode())

    class Stage(Resources):
        def docker(self, *args, **options):
            if self.phase == key and args[:2] == ('container','ls'):
                assert args[-1] == f'name=^/?{self.tag}-{key}$'
                if self.fault == 'work listing':
                    raise subprocess.CalledProcessError(19,['docker'])
            if args[0] == 'create':
                assert key != 'work' and args[args.index('--name')+1] == self.tag+'-'+key
                (self.root/cid).touch(exist_ok=False)
                return cid
            if args[0] == 'start':
                assert args == ('start','-ai',cid)
                raise subprocess.CalledProcessError(19,['docker'])
            return super().docker(*args,**options)

        def inspect(self, name):
            if name != key:
                return super().inspect(name)
            assert (self.root/self.ids[key]).is_file()
            stage = self.record['stages'][key]
            if 'config' not in stage:
                stage.update(config=digest(b'control'),cpu=1950000000,
                    memory=3840<<20,pids=496,network='bridge' if key=='prepare' else 'none',
                    log=dict(Type='local',Config={'max-size':'2m','max-file':'1','compress':'false'}))
                return dict(Status='created',Running=False,Pid=0)
            return dict(Status='exited',Running=False,Pid=0,ExitCode=19,OOMKilled=False,Error='')

        def event(self, action, value):
            super().event(action,value)
            if action == 'exited' and value[0] == key and self.fault in (130,143):
                signum = self.fault-128
                handlers[signum](signum,None)

        def persist(self):
            events = self.record['events']
            if self.fault == 'storage' and events and events[-1][1:] == ['exited',[key,cid,19]]:
                raise OSError
            super().persist()

        def execute(self):
            # Only the selected call from execute, with opaque stdin for setup.
            if key == 'work':
                self.launch(key,hosted.COMMON+hosted.WORK,780)
            else:
                script, seconds = (hosted.INIT,60) if key == 'init' else (hosted.COMMON+hosted.SETUP,600)
                assert not self.launch(key,script,seconds,b'input') and not self.record['status']

    def run(fault, errors, change=None, reason=None, *, partial=False, disposal=''):
        path = Path(tempfile.mkdtemp(dir=root))
        os.environ['RUNNER_TEMP'] = str(path)
        out = hosted.destination()
        out.mkdir()
        op = Stage(path,fault,0,{},path,until=key)
        op.disposal_fault = disposal
        op.initialize_files(not partial or key == 'work', initialized=True)
        (out/'admission.json').write_bytes(encoded(op.admission))
        (out/'local.go').write_bytes(b'x'*12079)
        failures = []
        finish_operation = op.finish
        def finish(code):
            assert op.record['errors'] == errors and code == op.record['status'] == errors[0][1]
            if fault in ('work listing','deadline'):
                if partial:
                    op.scratch.mkdir()
                assert key not in op.ids and key not in op.record['stages']
                assert not any(a=='create' and v==key for _,a,v in op.record['events'])
                assert any(a=='absent' and v==op.tag+'-'+key for _,a,v in op.record['events']) == (fault=='deadline')
            else:
                assert op.record['stages'][key]['code'] == 19
            if change:
                change(op.record)
            try:
                finish_operation(op.record['status'])
            except AssertionError as exc:
                failures.append(str(exc))
                raise
        handlers.clear()
        with (patch.object(hosted,'ENV',{'RUNNER_TEMP':str(path)}),
              patch.object(hosted,'Operation',return_value=op),
              patch.object(hosted.signal,'signal',side_effect=handlers.__setitem__),
              patch.object(op,'finish',side_effect=finish),
              patch.object(time,'time',return_value=op.deadline-899) if fault=='deadline' else nullcontext()):
            status = hosted.main()
        record = op.record
        names = {*op.ids.values(),*op.volumes.values()}
        assert len(names) == (4 if key == 'init' else 5)
        assert status == record['status'] == record['errors'][0][1]
        assert [v for _,a,v in record['events'] if a=='closed'] == list(op.ids)[1:]
        if partial:
            cause = [94,'command exit 94'] if key == 'work' else [125,'AssertionError']
            assert record['errors'] == errors + [['export',*cause]]
            assert 'inventory' not in record
        else:
            assert record['inventory'] == {'evidence-sentinel':[40,digest(op.sha.encode())]}
            assert any(e[1:] == ['exported','prefix'] for e in record['events'])
        if disposal:
            assert not failures
            disposal_controls(op,out,errors)
        elif change or partial:
            if change:
                assert failures == [reason], (key,fault,failures,reason)
            assert op.running and not record['removed'] and set(record['unverified_absence']) == names
            assert not any(a=='remove' for _,a,v in record['events'])
            assert all((path/name).is_file() for name in names)
        else:
            assert not failures and record['errors'] == errors, (fault,failures,record['errors'])
            assert record['phase'] == 'disposed'
            assert set(record['removed']) == names and record['unverified_absence'] == []
            assert not any((path/name).exists() for name in names)
            assert hosted.downloaded(out,op.sha,1) == status
            print(key,fault,errors,'closed, prefix exported, removed',len(names),'download',status)
        return out,op.sha,status

    def twins(fault, errors, cases):
        out,sha,status = run(fault,errors)
        original = (out/'operation.json').read_bytes()
        for label, replacement, absent, reason in cases:
            def change(record):
                events = record['events']
                index = next(i for i,e in enumerate(events) if e[1]=='error')
                if fault == 'work listing':
                    if absent:
                        events.insert(index,[events[index][0]-1,'absent',f'rename-1-1-{key}'])
                        index += 1
                else:
                    assert events[index+1][1:] == ['exited',[key,cid,19]]
                    index += 2
                tick = events[index][0]
                events[index:index+1] = [[tick+i,'error',v] for i,v in enumerate(replacement)]
                record['errors'] = [v for _,a,v in events if a=='error']
                record['status'] = record['errors'][0][1]
            run(fault,errors,change,reason)
            record = json.loads(original)
            change(record)
            (out/'operation.json').write_bytes(encoded(record))
            try:
                hosted.downloaded(out,sha,1)
            except AssertionError as exc:
                assert str(exc) == reason, (label,str(exc))
            else:
                raise AssertionError(label)
            (out/'operation.json').write_bytes(original)
            assert hosted.downloaded(out,sha,1) == status
            print(key,label,'retained, download refused',reason,'restored',status)
        run(fault,errors)

    invalid = 'unexpected operation error'
    if key == 'work':
        bad_json = [key,125,'JSONDecodeError']
        twins('work listing',[command],[
            ('command after absence',[command],True,'command after operation'),
            ('listing JSON',[bad_json],False,invalid),
            ('JSON after absence',[bad_json],True,invalid),
            ('empty check after absence',[assertion],True,invalid),
            ('early creation timeout',[timeout],True,'timeout after operation'),
        ])
        run('deadline',[timeout],partial=True)
        for disposal in ('evidence','checkout'):
            run('deadline',[timeout],disposal=disposal)
        run('work listing',[command],disposal='evidence')
        run('deadline',[timeout])
        return
    unstarted_controls(root,'lost create',key)
    unstarted_controls(root,'owned interrupt',key)
    unstarted_controls(root,'start command',key)
    cases = [('bare exit',[],False,'missing stage cause'),
             ('wrong error',[[key,125,'ValueError']],False,invalid),
             ('duplicate assertion',[assertion,assertion],False,'extra stage cause'),
             ('command after exit',[command],False,'command after operation'),
             ('timeout after exit',[timeout],False,'timeout after operation'),
             ('missing signal',[interrupted],False,invalid)]
    for code in (130,143):
        signal = [key,code,'signal']
        pair = [signal,interrupted]
        run(code,[command,*pair])
        cases.extend([
            ('missing interrupt',[signal],False,'unpaired interrupt'),
            ('reversed pair',[interrupted,signal],False,invalid),
            ('wrong phase',[signal,['work',125,'InterruptedError']],False,'unpaired interrupt'),
            ('duplicate pair',pair+pair,False,'extra stage cause'),
            ('assertion plus pair',[assertion,*pair],False,'extra stage cause'),
            ('pair plus assertion',[*pair,assertion],False,'extra stage cause'),
        ])
    run('storage',[command,[key,125,'OSError']])
    run('return',[command,assertion],partial=True)
    twins('return',[command,assertion],cases)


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


def parent_files(root: Path, code: int, complete: dict, case: str) -> tuple:
    scratch, out = root/'scratch', root/'evidence'
    scratch.mkdir()
    out.mkdir()
    sha = git('rev-parse','HEAD')
    tree = git('rev-parse',sha+'^{tree}')
    (out/'evidence-sentinel').write_bytes(sha.encode())
    stages = []
    faults = []
    with patch.object(work,'ROOT',scratch), patch.object(work,'OUT',out):
        (scratch/'history').mkdir()
        work.capacity()
        size = (8<<20)+1 if case.startswith('overage') else 1
        if case.startswith('validation'):
            count = int(case[-1])
            (scratch/'stages').mkdir()
            for i in range(count):
                node = NODES[i]
                stages.append(json.loads(complete['result.json'])['stages'][i])
                directory = scratch/'stages'/f'{i+1:02d}'
                directory.mkdir()
                (directory/'wait.json').write_bytes(encoded(dict(exit=0,pid=i+2,start=i+1)))
                (directory/'parent.log').write_bytes(b'prefix')
                (scratch/(node+'.xml')).write_bytes(complete[node+'.xml'])
                for ext in ('.xml','.json'):
                    (out/(node+ext)).write_bytes(complete[node+ext])
            # Real verifier fault at a clean boundary, before any next wait.
            try:
                work.build_identity(scratch/'missing-build')
            except FileNotFoundError:
                faults.append('validation')
            assert faults == ['validation']
            phase = 'post' if count == 2 else 'before'
            status = work.finalize(sha,tree,stages,125,phase,None,faults,True)
            assert status == 125 and (scratch/'manifest.json').is_file()
            return status, {p.name:p.read_bytes() for p in out.iterdir()}, scratch
        if code and case != 'second no XML':
            node, ordinal = NODES[0], 1
        else:
            # Keep the prior good prefix when the second wait crosses the limit.
            node, ordinal = NODES[1], 2
            first = json.loads(complete['result.json'])['stages'][0]
            stages.append(first)
            prior = scratch/'stages/01'
            prior.mkdir(parents=True)
            (prior/'wait.json').write_bytes(encoded(dict(exit=0,pid=2,start=1)))
            (prior/'parent.log').write_bytes(b'prefix')
            (scratch/(NODES[0]+'.xml')).write_bytes(complete[NODES[0]+'.xml'])
            if not code:
                (out/(node+'.json')).write_bytes(complete[node+'.json'])
            for name in (NODES[0]+'.xml', NODES[0]+'.json'):
                (out/name).write_bytes(complete[name])
        directory = scratch/'stages'/f'{ordinal:02d}'
        directory.mkdir(parents=True)
        script = (f'with open("history/retained","xb") as f: f.truncate({size})\n'
                  f'print("prefix",end=""); raise SystemExit({code})')
        with subprocess.Popen([sys.executable,'-I','-c',script], cwd=scratch, stdout=subprocess.PIPE) as child:
            stamp = int(Path(f'/proc/{child.pid}/stat').read_text().rsplit(')',1)[1].split()[19])
            log = child.stdout.read()
            attempt = work.wait_parent(child,stamp)
        assert attempt == dict(pid=child.pid,start=stamp,exit=code)
        assert (scratch/'history/retained').stat().st_size == size
        work.retain_wait(directory,attempt,log,faults)
        assert work.read(directory/'wait.json') == encoded(attempt)
        phase = 'started'
        if not case.endswith('no XML'):
            data = junit(node,code)
            (scratch/(node+'.xml')).write_bytes(data[:-1] if case=='torn' else data)
        try:
            observed = work.parent_xml(node,code)
        except work.ET.ParseError:
            assert case == 'torn'
            faults.append('validation')
        else:
            if observed is None:
                assert case.endswith('no XML')
                phase = 'wait'
            else:
                raw,error = observed
                (out/(node+'.xml')).write_bytes(junit(node,code,error))
                stages.append(dict(node=MODULE+'::'+node, ordinal=ordinal, seconds=1, **attempt,
                                   python=digest(b'prefix'),log_bytes=len(log),log_sha256=digest(log),
                                   xml_sha256=digest(raw),xml_bytes=len(raw),error=error))
                phase = 'xml' if code else 'post'
                if not code:
                    attempt = None
        status = work.finalize(sha,tree,stages,code,phase,attempt,faults,True,
                               wait_ns=1_000_000_000 if phase == 'wait' else None)
        if case == 'torn':
            assert status == 19 and not (scratch/'manifest.json').exists()
            detail = work.receipt(work.read(scratch/'incomplete.json'))
            assert detail['attempt'] == attempt and detail['xml_present'] == [True,False]
            assert detail['unattempted'] == [NODES[1]]
            assert detail['faults'] == ['validation','finalization']
        elif case.startswith('overage'):
            assert status == (code or 125)
            failure = work.receipt(work.read(out/'failure.json'))
            assert failure['faults'] == ['wait_capacity','final_capacity']
            assert failure['attempt'] == attempt and failure['phase'] == phase
            assert failure['unattempted'] == ([NODES[1]] if code else [])
        else:
            assert status == code and not faults
        return status, {p.name:p.read_bytes() for p in out.iterdir()}, scratch


def paired_refusals(op: Resources, case: str) -> None:
    # Start from a separately admitted download. Never use the failed local
    # export (which has no verified inventory) to prove download rejection.
    out = hosted.destination()
    status = op.record['status']
    original = (out/'operation.json').read_bytes()
    def exercise(label, reason, *, code=status, faults=None, span=None, later=(), elapsed=None, ticks=None):
        expected = status or (later[0][0] if later else 0)
        files = dict(op.files)
        result = json.loads(files['result.json'])
        result['exit'] = code
        files['result.json'] = encoded(result)
        if faults is not None:
            failure = json.loads(files['failure.json'])
            files['failure.json'] = encoded(dict(failure,exit=code,faults=faults))
        inventory = {k:[len(v),digest(v)] for k,v in files.items()}
        record = json.loads(original)
        record['inventory'] = inventory
        record['status'] = code
        stage = record['stages']['work']
        stage['code'] = stage['closed']['exit'] = code
        if code != status:
            record['errors'][0] = ['work',code,f'command exit {code}']
            for event in record['events']:
                if event[1] == 'error':
                    event[2] = record['errors'][0]
                if event[1] == 'exited' and event[2][0] == 'work':
                    event[2][2] = code
        if later:
            record['status'] = expected
            record['unverified_absence'] = []
            events = record['events']
            at = next(i for i,e in enumerate(events) if e[1:] == ['exited',['work',op.ids['work'],status]])
            for index,(value,cause) in enumerate(later,1):
                error = ['work',value,cause]
                record['errors'].append(error)
                events.insert(at+index,[events[at][0]+index,'error',error])
        if ticks:
            work_ticks(record,ticks)
        if span:
            stage['finished'] = stage['launched']+span
        if elapsed:
            stage['elapsed_ns'] = elapsed
        with tempfile.TemporaryDirectory(dir=op.root) as tmp:
            root = Path(tmp)
            os.environ['RUNNER_TEMP'] = tmp
            hosted.destination().mkdir()
            private = root/'scratch'
            shutil.copytree(op.scratch,private)
            (private/'manifest.json').write_bytes(encoded(inventory))
            local = Resources(root,'',code,files,private)
            current = local.record['stages']['work']
            if span:
                current['finished'] = current['launched']+span
            if elapsed:
                current['elapsed_ns'] = elapsed
            for value,cause in later:
                local.fail(value,cause)
            if ticks:
                work_ticks(local.record,ticks)
            # finish catches export faults but propagates journal failures.
            with patch.object(local,'error',wraps=local.error) as observed:
                try:
                    local.finish(code)
                except AssertionError as exc:
                    assert (later or ticks) and str(exc) == reason, (label,str(exc))
                else:
                    if reason:
                        assert not later and not ticks and observed.call_count == 1
                        assert str(observed.call_args.args[0]) == reason
                    else:
                        assert not observed.called and local.record['status'] == expected
                        assert len(local.record['removed']) == 6 and not local.running
            if reason:
                retained(local)
        os.environ['RUNNER_TEMP'] = str(op.root)
        for name,data in files.items():
            (out/'verified'/name).write_bytes(data)
        (out/'operation.json').write_bytes(encoded(record))
        try:
            observed_status = hosted.downloaded(out,op.sha,1)
        except AssertionError as exc:
            assert reason and str(exc) == reason, (label,str(exc))
        else:
            assert reason is None and observed_status == expected, label
        for name,data in op.files.items():
            (out/'verified'/name).write_bytes(data)
        (out/'operation.json').write_bytes(original)
        assert hosted.downloaded(out,op.sha,1) == status
        print(case,label,'removal and download',reason or expected,'restored download',status)

    if case.startswith('validation'):
        exercise('bare 19','unwitnessed verifier exit',code=19,faults=[])
        exercise('wrong 19','unwitnessed verifier exit',code=19,faults=['validation'])
        exercise('bare 125','unwitnessed verifier exit',faults=[])
        if case.endswith('0'):
            exercise('wait capacity','capacity without wait',faults=['wait_capacity'])
        if not case.endswith('2'):
            exercise('final only','no stopping fault',faults=['final_capacity'])
    if case in ('partial','no XML','second no XML'):
        exercise('wrong wait','failed child exit',code=125,faults=[])
    if case in ('restored fit','partial','no XML'):
        exercise('750 ms','serial parents exceed work',span=.75)
    if case == 'second no XML':
        exercise('prefix plus wait','serial parents exceed work',span=1.5)
    if case == 'restored fit':
        exercise('1 ms','serial parents exceed work',span=.001)
        exercise('one ns short','serial parents exceed work',elapsed=1_999_999_999)
    if case in ('restored fit','partial'):
        late = 125 if status else 19
        exercise('late command','command after operation',later=[(late,f'command exit {late}')])
        exercise('late timeout','timeout after operation',later=[(124,'timeout')])
        for name in ('CalledProcessError','TimeoutExpired','TimeoutError','InventedError',
                     'RuntimeError','AssertionError','InterruptedError'):
            exercise(name,'unexpected operation error',later=[(125,name)])
        for signal in (130,143):
            exercise(f'signal {signal}',None,later=[(signal,'signal'),(125,'InterruptedError')])
    if case in ('restored fit','partial','no XML','second no XML'):
        exercise('1 ms ticks','work exceeds event span',ticks=1_000_000)
        exercise('ticks one ns short','work exceeds event span',ticks=2_999_999_999)
        exercise('exact ticks',None,ticks=3_000_000_000)
    if case.startswith('validation') or case in ('restored fit','partial','no XML','second no XML'):
        with tempfile.TemporaryDirectory(dir=op.root) as tmp:
            os.environ['RUNNER_TEMP'] = tmp
            hosted.destination().mkdir()
            restored = Resources(Path(tmp),'',status,op.files,op.scratch)
            restored.finish(status)
            assert restored.record['status'] == status and len(restored.record['removed']) == 6
            print(case,'restored local removal',status)
        os.environ['RUNNER_TEMP'] = str(op.root)


def controls() -> None:
    if not __debug__:
        raise SystemExit(125)
    original = os.environ.get('RUNNER_TEMP')
    with tempfile.TemporaryDirectory() as scratch:
        dispatch_controls()
        driver_controls()
        complete = prefixes()
        interfaces(Path(scratch),complete)
        source_controls(Path(scratch))
        interpreter_controls(Path(scratch))
        try:
            ambiguous_create(Path(scratch))
            with patch.object(hosted,'DRIVER_SHA256',digest(b'x'*12079)):
                for fault in ('start command','start timeout','lost create','lost command','lost interrupted',
                              'lost storage','crossing','boundary','owned interrupt','intent interrupt',
                              'inspect interrupt','owned storage','intent storage','command storage'):
                    unstarted_controls(Path(scratch),fault)
                for key in ('work','prepare','init'):
                    launch_controls(Path(scratch),key)
            for case, fault, code in [(f'executed {code} {cut}',cut,code)
                                      for code in (0,19) for cut in ('scratch','evidence','checkout')] + [
                                      ('uncertain', 'stop', 0), ('altered', 'digest', 0),
                                      ('raw mismatch', 'raw', 19), ('combined', 'digest', 19), ('absence', 'listing', 19), ('peak','pressure',19),
                                      ('torn','incomplete',19), ('overage 19','',19), ('overage alone','',0),
                                      ('validation 0','',0), ('validation 1','',0), ('validation 2','',0),
                                      ('no XML','',19), ('second no XML','',19), ('workload','',19),
                                      ('restored fit','',0), ('partial', '', 19)]:
                root = Path(scratch) / case
                root.mkdir()
                os.environ['RUNNER_TEMP'] = str(root)
                hosted.destination().mkdir()
                status, files, private = parent_files(root,code,complete,case)
                op = Resources(root, fault, status, files, private, workload=case=='workload')
                if case.startswith('executed'):
                    op.disposal_fault = fault
                try:
                    op.finish(status)
                except (AssertionError, OSError) as error:
                    op.fail(125, type(error).__name__)
                receipt = json.loads((hosted.destination() / 'operation.json').read_bytes())
                assert receipt['status'] == (status or (125 if fault else 0))
                assert [entry[1] for entry in receipt['errors']] == ([status] if status else []) + ([125] if fault else [])
                retained = {p.name for p in root.iterdir() if p.is_file()}
                if case.startswith('executed'):
                    out = hosted.destination()
                    (out/'admission.json').write_bytes(encoded(op.admission))
                    (out/'local.go').write_bytes(b'x'*12079)
                    with patch.object(hosted,'DRIVER_SHA256',digest(b'x'*12079)):
                        disposal_controls(op,out,[['work',19,'command exit 19']] if code else [])
                elif fault:
                    expected = {*op.ids.values(), *op.volumes.values()}
                    if fault == 'listing':
                        expected.remove(op.ids['init'])
                    assert retained == expected and op.running and not receipt['removed']
                    assert op.copied == (fault != 'stop')
                    assert ('inventory' in receipt) == (fault in ('listing','pressure'))
                    if fault in ('digest','raw','listing','incomplete'):
                        out = hosted.destination()
                        (out/'admission.json').write_bytes(encoded(op.admission))
                        (out/'local.go').write_bytes(b'x'*12079)
                        with patch.object(hosted,'DRIVER_SHA256',digest(b'x'*12079)):
                            assert hosted.downloaded(out,op.sha,1) == (status or 125)
                else:
                    assert not retained and receipt['phase'] == 'disposed' and len(receipt['removed']) == 6
                    assert set(receipt['inventory']) == set(op.files)
                    out = hosted.destination()
                    (out/'admission.json').write_bytes(encoded(op.admission))
                    (out/'local.go').write_bytes(b'x'*12079)
                    with patch.object(hosted,'DRIVER_SHA256',digest(b'x'*12079)):
                        assert hosted.downloaded(out,op.sha,1) == status
                        if case in ('partial','restored fit'):
                            holder_download(op,out,status)
                        paired_refusals(op,case)
                    if case == 'partial':
                        archive_controls(op)
                print(case, receipt['phase'], receipt['status'], len(retained))
        finally:
            if original is None:
                os.environ.pop('RUNNER_TEMP', None)
            else:
                os.environ['RUNNER_TEMP'] = original


if __name__ == '__main__':
    controls()
