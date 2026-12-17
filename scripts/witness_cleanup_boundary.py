#!/usr/bin/env python3
"""Explicit finite disposable cleanup boundary witness; never an automated gate.

Creates only a new owned mode0700 /tmp repository. Shipping subprocesses own
eligibility/observation. Declarative command fixtures never clear the scanner.
"""
from __future__ import annotations

import argparse
import datetime as dt
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Any

CASES = ('T1', 'T2', 'T3', 'T4', 'O1', 'O2', 'O3', 'O4', 'B1', 'B2', 'B3', 'B4', 'B5', 'B6',
         'B7', 'B8', 'B9', 'N1', 'J1', 'P1', 'R1', 'R2', 'R3')
MARKER = 'HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)'


class Witness:
    def __init__(self, source: Path, root: Path, evidence: Path) -> None:
        self.source, self.root, self.evidence = source, root, evidence
        self.commands: list[dict[str, Any]] = []
        self.assertions: list[str] = []
        self.missing: list[str] = []
        self.scripts = source / 'runtime/skills/bundled/workspace-cleanup/scripts'
        self.workspace = root / 'workspace'
        self.primary = self.workspace / 'repos/fixture'
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', WORKSPACE=str(self.workspace),
                        PRIMARY=str(self.primary), AGENT='witness', ORG='fixture', ACTING_TASK='TASK-actor',
                        SESSION_ID='disposable-record-not-session-authority', CLEANUP_MARKER=MARKER,
                        CLEANUP_SESSION_DEADLINE=(dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)).isoformat())
        self.records: dict[str, Any] = {'TASK-actor': {'task_id': 'TASK-actor', 'assigned_agent': 'witness',
                                                     'status': 'in_progress', 'brief': MARKER}}
        self.setup()

    def write(self, path: Path, value: Any) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2) + '\n')
        return path

    def run(self, argv: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None,
            stdin: str | None = None) -> dict[str, Any]:
        where = cwd or self.workspace
        result = subprocess.run(argv, cwd=where, env=env or self.env, input=stdin,
                                capture_output=True, text=True, timeout=40)
        receipt = {'argv': argv, 'cwd': str(where), 'exit_code': result.returncode,
                   'stdout': result.stdout, 'stderr': result.stderr, 'error': None}
        self.commands.append(receipt)
        return receipt

    def check(self, condition: bool, assertion: str) -> None:
        if not condition:
            raise AssertionError(assertion)
        self.assertions.append(assertion)

    def setup(self) -> None:
        self.primary.mkdir(parents=True)
        for name in ('output', 'memory', 'artifacts', 'logs', '.codex', '.aws', '.agents', '.claude', 'config'):
            (self.workspace / name).mkdir()
        (self.workspace / 'task_history.md').write_text('Disposable history; no production records.\n')
        for argv in (['git', 'init', str(self.primary)], ['git', '-C', str(self.primary), 'config', 'user.email', 'witness@example.invalid'],
                     ['git', '-C', str(self.primary), 'config', 'user.name', 'Disposable witness']):
            self.check(self.run(argv)['exit_code'] == 0, 'disposable_git_setup')
        (self.primary / 'keeper').write_text('preserve\n')
        self.run(['git', '-C', str(self.primary), 'add', 'keeper'])
        self.check(self.run(['git', '-C', str(self.primary), 'commit', '-m', 'Disposable keeper'])['exit_code'] == 0, 'disposable_commit')
        self.fixtures = self.root / 'commands'
        self.fixtures.mkdir()
        self.reply = self.root / 'command-replies.json'
        self.log = self.root / 'fixture-commands.jsonl'
        self.counter = self.root / 'findmnt-count'
        self.sink = self.root / 'submit-count.jsonl'
        self.env.update(PATH=str(self.fixtures) + os.pathsep + os.environ['PATH'],
                        WITNESS_REPLIES=str(self.reply), WITNESS_LOG=str(self.log), WITNESS_COUNT=str(self.counter),
                        WITNESS_SINK=str(self.sink))
        fixture = '''#!{python}
import json, os, pathlib, subprocess, sys
name=pathlib.Path(sys.argv[0]).name
args=sys.argv[1:]
with open(os.environ['WITNESS_LOG'],'a') as f: f.write(json.dumps([name,*args])+'\\n')
replies=json.loads(pathlib.Path(os.environ['WITNESS_REPLIES']).read_text())
if name=='happyranch':
 if args[:2]==['jobs','submit']:
  with open(os.environ['WITNESS_SINK'],'a') as f: f.write(pathlib.Path(args[args.index('--from-file')+1]).read_text().replace('\\n','')+'\\n')
  print('controlled rejection',file=sys.stderr); sys.exit(17)
 if args[:1]!=['recall'] or args[-1] not in replies['tasks']: sys.exit(91)
 if 'owner_errors' in replies:
  message=replies['owner_errors'].pop(0)
  pathlib.Path(os.environ['WITNESS_REPLIES']).write_text(json.dumps(replies))
  if message: print(message); sys.exit(1)
 print(json.dumps(replies['tasks'][args[-1]])); sys.exit(0)
if name=='findmnt':
 p=pathlib.Path(os.environ['WITNESS_COUNT']); count=int(p.read_text())+1 if p.exists() else 1; p.write_text(str(count))
 item=replies['findmnt'].get(str(count),replies['findmnt']['default'])
 if item.get('chmod'): os.chmod(item['chmod'],0o700)
 if item.get('drift'): os.chmod(item['drift'],0o711)
 if item.get('deny'): os.chmod(item['deny'],0o000)
 if item.get('block_file'): pathlib.Path(item['block_file']).mkdir()
 print(item['stdout'],end=''); print(item.get('stderr',''),end='',file=sys.stderr); sys.exit(item['exit_code'])
sys.exit(92)
'''.format(python=sys.executable)
        for name in ('happyranch', 'findmnt'):
            path = self.fixtures / name
            path.write_text(fixture)
            path.chmod(0o700)
        native = self.run(['findmnt', '--json', '--list', '--output', 'TARGET,SOURCE,FSTYPE,OPTIONS'],
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        self.check(native['exit_code'] == 0, 'native_findmnt_prerequisite')
        self.native_mount = {'exit_code': 0, 'stdout': native['stdout'], 'stderr': ''}
        self.replies: dict[str, Any] = {'tasks': self.records, 'findmnt': {'default': self.native_mount}}
        self.sync()
        self.history = self.write(self.root / 'history.json', {'complete': True,
                       'sources': [{'path': str(self.workspace / 'task_history.md'),
                                    'sha256': hashlib.sha256((self.workspace / 'task_history.md').read_bytes()).hexdigest()}],
                       'excluded_paths': []})

    def sync(self) -> None:
        self.write(self.reply, self.replies)

    def candidate(self, task_id: str, completed: str | None = None) -> dict[str, Any]:
        path = self.primary / '.claude/worktrees' / task_id
        self.check(self.run(['git', '-C', str(self.primary), 'worktree', 'add', str(path), '-b', 'task/' + task_id])['exit_code'] == 0,
                   'registered_disposable_worktree')
        record = {'task_id': task_id, 'assigned_agent': 'witness', 'status': 'completed',
                  'completed_at': completed or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=10)).isoformat()}
        self.records[task_id] = record
        self.sync()
        measure = self.run(['du', '-s', '--block-size=1', str(path)])
        self.check(measure['exit_code'] == 0, 'native_size_receipt')
        return {'candidate': str(path), 'containing': str(path), 'kind': 'worktree',
                'allocated_bytes': int(measure['stdout'].split()[0]), 'listing': dict(record), 'measurement_receipts': [measure]}

    def inventory(self, rows: list[dict[str, Any]]) -> Path:
        git = self.run(['git', '-C', str(self.primary), 'worktree', 'list', '--porcelain'])
        # The assigned and filtered trigger receipts are declarative command
        # fixtures, clearly labelled; no live task/history mutation occurs.
        actor = self.run(['happyranch', 'recall', '--org', 'fixture', 'TASK-actor'])
        return self.write(self.root / 'inventory.json', {'complete': True,
                          'binding': {key: self.env[key] for key in ('WORKSPACE', 'PRIMARY', 'AGENT', 'ORG', 'ACTING_TASK', 'SESSION_ID', 'CLEANUP_MARKER')},
                          'repositories_state': 'present', 'repository_receipts': [git],
                          'assigned_task_receipts': [actor], 'trigger_history_receipts': [actor], 'candidates': rows})

    def prepare(self, inventory: Path, name: str, scripts: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        output = self.root / name
        receipt = self.run([sys.executable, str((scripts or self.scripts) / 'prepare_cleanup.py'), 'prepare',
                            '--inventory', str(inventory), '--history-exclusions', str(self.history), '--output-dir', str(output), '--max-candidates', '40'])
        return receipt, json.loads((output / 'preparation.json').read_text())

    def copy_scripts(self, name: str) -> Path:
        path = self.root / name / 'scripts'
        shutil.copytree(self.scripts, path)
        shutil.copyfile(self.scripts.parent / 'SKILL.md', path.parent / 'SKILL.md')
        return path

    def mutate(self, scripts: Path, filename: str, old: str, new: str) -> None:
        path = scripts / filename
        text = path.read_text()
        self.check(old in text, 'scratch_mutation_target_present:' + filename)
        path.write_text(text.replace(old, new, 1))

    def observed(self, manifest: Path, name: str, scripts: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        if self.counter.exists():
            self.counter.unlink()
        self.sync()
        output = self.root / name
        receipt = self.run([sys.executable, str((scripts or self.scripts) / 'observe_cleanup_batch.py'), 'run',
                            '--manifest', str(manifest), '--journal', str(output / 'journal.jsonl'),
                            '--history-exclusions', str(self.history), '--evidence-dir', str(output),
                            '--max-candidates', '40', '--deadline-seconds', '1', '--candidate-timeout-seconds', '5'])
        sequence_path = output / 'sequence.json'
        fallback = json.loads(receipt['stdout']) if receipt['stdout'].strip() else None
        sequence = (fallback['sequence'] if fallback and fallback.get('kind') == 'cleanup_sequence_fallback'
                    else json.loads(sequence_path.read_text()) if sequence_path.is_file() else {})
        return receipt, sequence


def t1(w: Witness) -> None:
    row = w.candidate('TASK-equivalent', '2026-01-01T00:00:00Z')
    positive = []
    for number, instant in enumerate(('2026-01-01T00:00:00Z', '2026-01-01T00:00:00+00:00', '2026-01-01T08:00:00+08:00')):
        w.records['TASK-equivalent']['completed_at'] = instant
        w.sync()
        receipt, prep = w.prepare(w.inventory([row]), 'equivalent-' + str(number))
        w.check(receipt['exit_code'] == 0 and prep['state'] == 'prepared_nonempty', 'equivalent_aware_positive:' + instant)
        positive.append(prep['manifest'])
    w.check(all(item == positive[0] for item in positive), 'same_literal_eligible_set')
    scratch = w.copy_scripts('lexical-regression')
    w.mutate(scratch, 'prepare_cleanup.py', "and aware_instant(listed.get('completed_at'))\n            == aware_instant(fresh.get('completed_at'))", "and listed.get('completed_at') == fresh.get('completed_at')")
    receipt, prep = w.prepare(w.inventory([row]), 'red-lexical', scratch)
    w.check(receipt['exit_code'] != 0 and not prep['manifest'], 'lexical_regression_detected')


def t2(w: Witness) -> None:
    code = '''import datetime as d, json, sys
sys.path.insert(0,sys.argv[1]); from prepare_cleanup import retention_eligible
now=d.datetime(2026,1,10,tzinfo=d.timezone.utc)
print(json.dumps([[retention_eligible({'status':'completed','completed_at':(now-d.timedelta(seconds=f,microseconds=x)).isoformat()},f,now) for x in (-1,0,1)] for f in (86400,604800)]))'''
    receipt = w.run([sys.executable, '-c', code, str(w.scripts)])
    w.check(receipt['exit_code'] == 0 and json.loads(receipt['stdout']) == [[False, True, True]] * 2, 'exact_inclusive_floors_callable_only')
    for number, value in enumerate((None, '', 'broken', '2026-01-01T00:00:00',
                                    (dt.datetime.now(dt.timezone.utc)-dt.timedelta(seconds=30)).isoformat(), '2026-01-01T00:00:00Z')):
        path = w.write(w.root / 'record.json', {'status': 'completed', 'completed_at': value})
        for floor in (86400, 604800):
            receipt = w.run([sys.executable, str(w.scripts / 'prepare_cleanup.py'), 'retention', '--task-json', str(path), '--floor-seconds', str(floor)])
            w.check((receipt['exit_code'] == 0) == (number == 5), 'retention_cli_strict:' + str(number) + ':' + str(floor))
    row = w.candidate('TASK-strict', '2026-01-01T00:00:00')
    receipt = w.run(['bash', str(w.scripts / 'run_cleanup_candidate.sh'), row['candidate'], row['containing']])
    w.check(receipt['exit_code'] == 2 and json.loads(receipt['stdout'])['reason'] == 'gate:retention-age', 'full_candidate_naive_retention_refusal')
    w.records['TASK-strict']['completed_at'] = '2026-01-01T00:00:00Z'
    w.sync()
    receipt = w.run(['bash', str(w.scripts / 'run_cleanup_candidate.sh'), row['candidate'], row['containing']])
    w.check(receipt['exit_code'] == 2 and json.loads(receipt['stdout'])['reason'] != 'gate:retention-age', 'aware_old_advances_to_blocked_join_no_scanner')
    row['listing']['completed_at'] = '2026-01-01T00:00:00Z'
    for number, change in enumerate(({'completed_at': '2026-01-01T00:00:01Z'}, {'status': 'failed'}, {'assigned_agent': 'other'})):
        w.records['TASK-strict'] = dict(row['listing'], **change)
        w.sync()
        receipt, prep = w.prepare(w.inventory([row]), 'changed-' + str(number))
        w.check(receipt['exit_code'] != 0 and not prep['manifest'], 'changed_snapshot_refused:' + str(number))
    scratch = w.copy_scripts('naive-regression')
    path = scratch / 'prepare_cleanup.py'
    text = path.read_text()
    at = text.index('\ndef retention_eligible')
    text = text[:at] + '''\n_strict_aware = aware_instant
def aware_instant(value):
    if isinstance(value,str) and len(value)==19:
        return dt.datetime.fromisoformat(value).replace(tzinfo=dt.timezone.utc)
    return _strict_aware(value)
''' + text[at:]
    path.write_text(text)
    w.records['TASK-strict'] = dict(row['listing'], completed_at='2026-01-01T00:00:00')
    w.sync()
    receipt = w.run(['bash', str(scratch / 'run_cleanup_candidate.sh'), row['candidate'], row['containing']])
    w.check(json.loads(receipt['stdout'])['reason'] != 'gate:retention-age', 'naive_coercion_regression_detected_by_full_candidate_oracle')
    w.missing.append('Exact preparation wall-clock equality is not scheduled; callable arithmetic equality only. Second action-time pass source inspected; witness never reaches scanner.')


def t3(w: Witness) -> None:
    rows = [w.candidate('TASK-cap-' + str(number)) for number in range(42)]
    w.records['TASK-cap-0']['completed_at'] = '2025-01-01T00:00:00Z'
    rows[0]['listing'] = dict(w.records['TASK-cap-0'])
    w.sync()
    inventory = w.inventory(rows)
    w.records['TASK-cap-0']['completed_at'] = '2025-01-01T00:00:01Z'
    w.sync()
    receipt, prep = w.prepare(inventory, 'cap')
    w.check(receipt['exit_code'] == 0 and len(prep['frozen_selection']) == 40 and len(prep['manifest']) == 39, 'frozen_cap_no_refill_after_changed_row')
    scratch = w.copy_scripts('cap-regression')
    w.mutate(scratch, 'prepare_cleanup.py', '[:max_candidates]', '[:max_candidates+1]')
    _, red = w.prepare(inventory, 'red-cap', scratch)
    w.check(len(red['frozen_selection']) == 41, 'cap_regression_detected')
    history = json.loads(w.history.read_text())
    history['excluded_paths'] = [rows[1]['containing']]
    w.write(w.history, history)
    young = dict(rows[2], listing=dict(rows[2]['listing'], completed_at=dt.datetime.now(dt.timezone.utc).isoformat()))
    unknown = dict(rows[3], listing=dict(rows[3]['listing'], completed_at=None))
    _, mixed = w.prepare(w.inventory([rows[1], young, unknown, rows[4]]), 'mixed')
    w.check(len(mixed['manifest']) == 1 and mixed['manifest'][0]['candidate'] == rows[4]['candidate'], 'mixed_useful_with_young_unknown_history_exclusions')
    _, empty = w.prepare(w.inventory([]), 'empty')
    w.check(empty['state'] == 'no_candidates_complete', 'honest_complete_empty')
    empty_preparation = w.root / 'empty/preparation.json'
    receipt = w.run([sys.executable, str(w.scripts / 'observe_cleanup_batch.py'), 'job-request', '--preparation', str(empty_preparation), '--output', str(w.root / 'empty-request.json'), '--evidence-dir', str(w.workspace / 'output/TASK-actor/empty-request')])
    w.check(receipt['exit_code'] == 0 and not (w.root / 'empty-request.json').exists(), 'honest_empty_no_request')
    data = json.loads((w.root / 'inventory.json').read_text()); data['repository_receipts'][0]['exit_code'] = 17
    path = w.write(w.root / 'bad-inventory.json', data)
    receipt, bad = w.prepare(path, 'bad-inventory')
    w.check(receipt['exit_code'] != 0 and bad['state'] == 'incomplete' and not bad['manifest'], 'failed_inventory_not_empty')
    history['complete'] = False; w.write(w.history, history)
    receipt, bad = w.prepare(w.inventory([]), 'bad-history')
    w.check(receipt['exit_code'] != 0 and bad['state'] == 'incomplete', 'incomplete_history_not_empty')
    history['complete'] = True; w.write(w.history, history)
    cache = Path(rows[1]['containing']) / 'node_modules'; cache.mkdir()
    cache_row = dict(rows[1], candidate=str(cache), kind='cache')
    _, overlap = w.prepare(w.inventory([cache_row, rows[4]]), 'cache-overlap')
    w.check(len(overlap['manifest']) == 1 and overlap['rows'][0]['reason'] == 'historical_overlap', 'historical_containing_cache_overlap')
    receipt = w.run([sys.executable, str(w.scripts / 'observe_cleanup_batch.py'), 'job-request', '--preparation', str(w.root / 'bad-inventory/preparation.json'), '--output', str(w.root / 'bad-request.json'), '--evidence-dir', str(w.workspace / 'output/TASK-actor/bad-request')])
    w.check(receipt['exit_code'] != 0 and not (w.root / 'bad-request.json').exists(), 'incomplete_inventory_no_request')
    scratch_empty = w.copy_scripts('empty-fallthrough-regression')
    w.mutate(scratch_empty, 'prepare_cleanup.py', "report['state'] = 'incomplete'", "report['state'] = 'no_candidates_complete'")
    receipt, red_empty = w.prepare(path, 'red-empty-fallthrough', scratch_empty)
    w.check(receipt['exit_code'] == 0 and red_empty['state'] == 'no_candidates_complete', 'empty_fallthrough_regression_detected')
    scratch_refill = w.copy_scripts('refill-regression')
    w.mutate(scratch_refill, 'prepare_cleanup.py', 'for _, candidate, row in selected:', 'for _, candidate, row in selected + [item for item in candidates if item not in selected][:1]:')
    inventory = w.inventory(rows)
    w.records['TASK-cap-0']['completed_at'] = '2025-01-01T00:00:01Z'; w.sync()
    _, refilled = w.prepare(inventory, 'red-refill', scratch_refill)
    w.check(any(item['candidate'] not in refilled['frozen_selection'] for item in refilled['manifest']), 'refill_regression_detected_literal_candidate_outside_frozen_set')


def o1(w: Witness) -> None:
    manifest = w.write(w.root / 'manifest.json', [])
    (w.fixtures / 'findmnt').rename(w.fixtures / 'findmnt-disabled')
    receipt = w.run([sys.executable, str(w.scripts / 'observe_cleanup_batch.py'), 'observe', '--manifest', str(manifest),
                     '--history-exclusions', str(w.history), '--evidence-dir', str(w.root / 'observe-native'), '--phase', 'before'])
    observation = json.loads((w.root / 'observe-native/before.json').read_text())
    if observation['context']['complete'] is not True:
        w.missing.append('Supported host context unavailable: ' + json.dumps(observation['context']['errors']))
        return
    w.check(receipt['exit_code'] == 0, 'actual_supported_host_native_mount_observation')
    paths = {row['path'] for row in observation['protected']['metadata']}
    w.check(str(w.workspace / '.codex') in paths and str(w.workspace / '.aws') in paths, 'workspace_codex_aws_metadata_included')
    reads = observation['context']['reads']
    if reads['root_pid_ns']['error'] or reads['root_mnt_ns']['error']:
        w.check(observation['complete'], 'natural_root_namespace_denial_is_diagnostic')
    else:
        w.missing.append('Natural root namespace denial venue absent; no elevation or namespace change attempted.')
    if reads['root_pid_ns']['error'] or reads['root_mnt_ns']['error']:
        scratch = w.copy_scripts('root-namespace-veto-regression')
        w.mutate(scratch, 'observe_cleanup_batch.py', "    return {'uid': os.getuid()", "    if reads['root_pid_ns']['error'] or reads['root_mnt_ns']['error']:\n        errors.append('regressed_root_namespace_veto')\n    return {'uid': os.getuid()")
        receipt = w.run([sys.executable, str(scratch / 'observe_cleanup_batch.py'), 'observe', '--manifest', str(manifest), '--history-exclusions', str(w.history), '--evidence-dir', str(w.root / 'red-root-veto'), '--phase', 'before'])
        w.check(receipt['exit_code'] != 0, 'root_namespace_veto_regression_detected_in_actual_host')
    w.missing.append('Unavailable-self-context denial-specific supported venue remains missing; no namespace/privilege change authorized.')


def o2(w: Witness) -> None:
    row = w.candidate('TASK-baseline', dt.datetime.now(dt.timezone.utc).isoformat())
    manifest = w.write(w.root / 'manifest.json', [{key: row[key] for key in ('candidate', 'containing', 'kind', 'allocated_bytes')}])
    for name, fault in (('findmnt-failure', {'exit_code': 17, 'stdout': '', 'stderr': 'controlled mount failure'}),
                        ('malformed-mount', {'exit_code': 0, 'stdout': '{}', 'stderr': ''})):
        w.replies['findmnt'] = {'default': fault}
        receipt, seq = w.observed(manifest, name)
        w.check(receipt['exit_code'] != 0 and seq.get('batch_started') is False
                and not (w.root / name / 'journal.jsonl').exists(), 'baseline_zero_batch_journal:' + name)
    blocked = w.root / 'blocked'
    blocked.mkdir(); (blocked / 'secret').mkdir(); blocked.chmod(0)
    (w.workspace / '.aws').rmdir(); (w.workspace / '.aws').symlink_to(blocked / 'secret')
    w.replies['findmnt'] = {'default': w.native_mount}
    try:
        receipt, seq = w.observed(manifest, 'denied-parent')
        w.check(receipt['exit_code'] != 0 and seq.get('batch_started') is False, 'unreadable_protected_parent_zero_batch')
    finally:
        blocked.chmod(0o700)
    (w.workspace / '.aws').unlink(); (w.workspace / '.aws').mkdir()
    scratch = w.copy_scripts('baseline-admission-regression')
    w.mutate(scratch, 'observe_cleanup_batch.py', "    if sequence['baseline']['complete']:", '    if True:')
    w.replies['findmnt'] = {'default': {'exit_code': 17, 'stdout': '', 'stderr': 'controlled baseline failure'}}
    receipt, seq = w.observed(manifest, 'red-baseline-admission', scratch)
    w.check(seq['batch_started'] is True and (w.root / 'red-baseline-admission/journal.jsonl').is_file(), 'baseline_admission_regression_detected_by_forbidden_native_journal')


def o3(w: Witness) -> None:
    row = w.candidate('TASK-refusal', dt.datetime.now(dt.timezone.utc).isoformat())
    manifest = w.write(w.root / 'manifest.json', [{key: row[key] for key in ('candidate', 'containing', 'kind', 'allocated_bytes')}])
    native_sequences = []
    variants = [('clean', manifest, {'default': w.native_mount}),
                ('post-failure', manifest, {'default': w.native_mount, '2': {'exit_code': 17, 'stdout': '', 'stderr': 'controlled after failure'}}),
                ('batch-failure', w.write(w.root / 'bad-manifest.json', [{'bad': 'schema'}]), {'default': w.native_mount}),
                ('both-failures', w.root / 'bad-manifest.json', {'default': w.native_mount, '2': {'exit_code': 17, 'stdout': '', 'stderr': 'controlled after failure'}}),
                ('protected-drift', manifest, {'default': w.native_mount, '2': dict(w.native_mount, drift=str(w.workspace / '.codex'))})]
    for name, path, replies in variants:
        w.replies['findmnt'] = replies
        receipt, seq = w.observed(path, name)
        if seq.get('batch_started') is not True:
            w.missing.append('O3 requires supported host context; baseline refused: ' + json.dumps(seq.get('baseline')))
            return
        w.check((receipt['exit_code'] == 0) == (name == 'clean'), 'sequence_exit:' + name)
        if name in ('clean', 'post-failure', 'protected-drift'):
            journal = [json.loads(line) for line in (w.root / name / 'journal.jsonl').read_text().splitlines()]
            w.check(len(journal) == 1 and journal[0]['receipt']['reason'] == 'gate:retention-age', 'actual_native_refusal_journal:' + name)
            w.check(seq['batch']['exit_code'] == 0, 'batch_success_preserved:' + name)
        if name == 'both-failures':
            w.check(seq['batch']['exit_code'] != 0 and not seq['postcheck']['complete'], 'both_native_causes_preserved')
        native_sequences.append(seq)
    scratch = w.copy_scripts('exit-masking-regression')
    w.mutate(scratch, 'observe_cleanup_batch.py', 'return 0 if sequence[\'complete\'] else 2', "return sequence['batch']['exit_code'] if sequence['batch_started'] else 2")
    w.replies['findmnt'] = {'default': w.native_mount, '2': {'exit_code': 17, 'stdout': '', 'stderr': 'controlled after failure'}}
    receipt, seq = w.observed(manifest, 'red-exit-masking', scratch)
    w.check(receipt['exit_code'] == 0 and seq['complete'] is False, 'post_failure_masking_regression_detected')
    mounts = json.loads(w.native_mount['stdout'])
    mounts['filesystems'][0]['source'] += '-controlled-drift'
    w.replies['findmnt'] = {'default': w.native_mount, '2': dict(w.native_mount, stdout=json.dumps(mounts))}
    receipt, seq = w.observed(manifest, 'mount-drift')
    w.check(receipt['exit_code'] != 0 and 'protected_changed:findmnt' in seq['postcheck']['errors'], 'controlled_mount_drift_nonzero')
    missing_output = w.root / 'missing-post'
    w.replies['findmnt'] = {'default': w.native_mount, '2': dict(w.native_mount, deny=str(missing_output))}
    try:
        receipt, seq = w.observed(manifest, 'missing-post')
    finally:
        missing_output.chmod(0o700)
    w.check(receipt['exit_code'] != 0 and not (missing_output / 'after.json').exists() and seq.get('unknown_postcondition') is True and seq.get('batch', {}).get('exit_code') == 0
            and seq.get('write_errors') and (missing_output / 'journal.jsonl').is_file(),
            'native_post_receipt_write_failure_retains_batch_and_sequence')
    w.missing.append('O3 proves sequencing with native refusals, never deletion or scanner authority.')


def o4(w: Witness) -> None:
    # Synthetic Linux proc inputs allow a disposable empty batch in containers.
    # The owner CLI capture, observer, batch and evidence writers are real.
    driver = r"""
import sys
sys.path.insert(0, sys.argv[1])
import observe_cleanup_batch as observer
proc = {'comm': 'systemd\n', 'mountinfo': '1 0 8:1 / / rw - ext4 /dev/fixture rw\n2 1 0:1 / /proc rw - proc proc rw\n'}
observer._read = lambda path, *args: {'path': str(path), 'value': proc[path.name], 'error': None}
sys.exit(observer.main(sys.argv[2:]))
"""
    manifest = w.write(w.root / 'empty.json', [])
    busy = 'Error (503): {"detail":"census_database_busy"}'
    deadline = busy.replace('busy', 'deadline')
    actor = ['happyranch', 'recall', '--org', 'fixture', 'TASK-actor']
    for name, before, after, halt in (
        ('recover', [busy, None], [deadline, None], 'complete'),
        ('busy-before', [busy, busy], [], 'baseline_incomplete'),
        ('busy-after', [None], [busy, busy], 'batch_or_postcheck_incomplete'),
        ('lookalike', [busy.replace('busy', 'busy_extra')], [], 'baseline_incomplete'),
    ):
        output = w.workspace / 'output/TASK-actor' / name
        w.replies['owner_errors'] = before + after
        w.sync()
        log = w.root / (name + '.jsonl')
        result = w.run([sys.executable, '-c', driver, str(w.scripts), 'run', '--manifest', str(manifest),
                        '--history-exclusions', str(w.history), '--journal', str(output / 'journal.jsonl'),
                        '--evidence-dir', str(output)], env=dict(w.env, WITNESS_LOG=str(log)))
        sequence = json.loads((output / 'sequence.json').read_text())
        success = halt == 'complete'
        w.check(result['exit_code'] == (0 if success else 2) and sequence['halt_reason'] == halt
                and sequence['complete'] is success and sequence['unknown_postcondition'] is (not success)
                and sequence['batch_started'] == bool(after)
                and (output / 'journal.jsonl').exists() == bool(after), 'O4_sequence_' + name)
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        w.check([args for args in calls if args[0] == 'happyranch'] == [actor] * len(before + after),
                'O4_owner_calls_' + name)
        for phase, replies in (('before', before), ('after', after)):
            if len(replies) != 2:
                continue
            observation = json.loads((output / (phase + '.json')).read_text())
            first, second = observation['owner_attempts']
            gap = dt.datetime.fromisoformat(second['started_at']) - dt.datetime.fromisoformat(first['ended_at'])
            w.check(first['stdout'] == replies[0] + '\n' and first['exit_code'] == 1
                    and gap >= dt.timedelta(milliseconds=300) and first['argv'] == second['argv'] == actor
                    and second['exit_code'] == int(bool(replies[1]))
                    and second['stdout'] == (replies[1] or json.dumps(w.records['TASK-actor'])) + '\n',
                    f'O4_receipts_{name}_{phase}')
            if success:
                w.check(second == observation['owner_receipt'], 'O4_final_owner_' + phase)


def b1(w: Witness) -> None:
    first = w.candidate('TASK-10284')
    second = w.candidate('TASK-10306', dt.datetime.now(dt.timezone.utc).isoformat())
    w.check(w.run(['git', '-C', first['containing'], 'checkout', '-b', 'different-branch'])['exit_code'] == 0,
            'B1_real_containing_branch_mismatch')
    # Equal advertised sizes make the literal TASK names determine row order.
    manifest = w.write(w.root / 'manifest.json', [dict(
        candidate=row['candidate'], containing=row['containing'], kind=row['kind'], allocated_bytes=0,
    ) for row in (first, second)])
    output = w.workspace / 'output/TASK-actor/batch'
    receipt = w.run([sys.executable, str(w.scripts / 'run_cleanup_batch.py'),
                     '--manifest', str(manifest), '--history-exclusions', str(w.history),
                     '--journal', str(output / 'journal.jsonl'), '--evidence-dir', str(output),
                     '--deadline-seconds', '30', '--candidate-timeout-seconds', '10'])
    w.check(receipt['exit_code'] == 0, 'B1_early_refusal_batch_continues')
    rows = [json.loads(line) for line in (output / 'journal.jsonl').read_text().splitlines()]
    w.check(len(rows) == 2 and rows[0]['candidate'] == first['candidate']
            and rows[0]['exit_code'] == 2 and rows[0]['error'] is None
            and rows[0]['receipt'] == {'decision': 'refused', 'reason': 'task_mapping_branch'},
            'B1_branch_refusal_journaled_exit2')
    w.check(rows[1]['candidate'] == second['candidate'] and rows[1]['exit_code'] == 2
            and rows[1]['receipt'] == {'decision': 'refused', 'reason': 'gate:retention-age'},
            'B1_next_row_reaches_eligibility')
    attempt = output / 'attempts/1'
    scratch = list(attempt.glob('gates.*'))
    w.check(len(scratch) == 1 and scratch[0].is_dir() and not list(scratch[0].iterdir())
            and json.loads((attempt / 'terminal-native.json').read_text())['native_inputs'] == []
            and (attempt / 'ack.json').is_file() and (output / 'attempts/2/ack.json').is_file(),
            'B1_empty_native_namespace_acknowledged')
    w.check(all(Path(row['candidate']).is_dir() for row in (first, second)), 'B1_candidates_preserved')


def b2(w: Witness) -> None:
    rows = [w.candidate(task) for task in ('TASK-10284', 'TASK-10306')]
    manifest = w.write(w.root / 'manifest.json', [dict(
        candidate=row['candidate'], containing=row['containing'], kind=row['kind'], allocated_bytes=0,
    ) for row in rows])
    scripts = w.copy_scripts('missing-namespace')
    # Fault only the runner's namespace creation: a non-refusal return with no
    # namespace must retain the native publication cause and stop admission.
    w.mutate(scripts, 'run_cleanup_candidate.sh',
             '  if ! WC_TMP="$(mktemp -d "$WC_ATTEMPT/gates.XXXXXX")"; then\n'
             '    { _wc_refuse "scratch"; return 2; }\n  fi\n', '  return 0\n')
    output = w.workspace / 'output/TASK-actor/batch'
    receipt = w.run([sys.executable, str(scripts / 'run_cleanup_batch.py'),
                     '--manifest', str(manifest), '--history-exclusions', str(w.history),
                     '--journal', str(output / 'journal.jsonl'), '--evidence-dir', str(output),
                     '--deadline-seconds', '30', '--candidate-timeout-seconds', '10'])
    failure = json.loads(receipt['stdout'])
    w.check(receipt['exit_code'] == 3 and failure.get('kind') == 'cleanup_terminal_publication_failure'
            and failure['error'] == 'ValueError:native_gate_namespace_missing'
            and failure['row']['exit_code'] == 0 and failure['row']['receipt'] is None
            and (output / 'journal.jsonl').read_bytes() == b''
            and not (output / 'attempts/1/ack.json').exists()
            and not (output / 'attempts/2').exists(), 'B2_missing_namespace_non_refusal_halts')
    w.check(all(Path(row['candidate']).is_dir() for row in rows), 'B2_candidates_preserved')


def batch_group(w: Witness, mode: str) -> None:
    if sys.platform != 'linux':
        raise RuntimeError('group witness requires Linux /proc state synchronization')
    rows = [w.candidate('TASK-' + mode + '-' + str(index), dt.datetime.now(dt.timezone.utc).isoformat())
            for index in (1, 2)]
    manifest = w.write(w.root / ('manifest-' + mode + '.json'), [dict(
        candidate=row['candidate'], containing=row['containing'], kind=row['kind'], allocated_bytes=0,
    ) for row in rows])
    output = w.workspace / 'output/TASK-actor' / mode
    # Keep the runner in this private witness session so this parent can own
    # and reap a second real child in its group. Only process birth changes;
    # the shipping runner, classifier, stop, journal and acknowledgement run.
    script = '''
import json, os, pathlib, signal, subprocess, sys, time
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import run_cleanup_batch as batch
mode, state_path = sys.argv[2:4]
original = subprocess.Popen
children, states = [], []
def spawn(command, *args, **kwargs):
    candidate = isinstance(command, list) and command[:1] == ['bash']
    if candidate:
        kwargs['start_new_session'] = False
        kwargs['process_group'] = 0
    process = original(command, *args, **kwargs)
    if candidate:
      for member in (('zombie', 'live') if mode == 'mixed' else (mode,)):
        code = ('import os,signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); '
                'os.write(1,bytes([82])); ' +
                ('os._exit(0)' if member in ('zombie', 'reaped') else 'time.sleep(30)'))
        if member == 'threaded':
            code = ('import ctypes,os,signal,threading,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); '
                    'threading.Thread(target=time.sleep,args=(30,)).start(); '
                    'os.write(1,bytes([82])); ctypes.CDLL(None).pthread_exit(None)')
        child = original([sys.executable, '-c', code], process_group=process.pid,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        children.append(child)
        if child.stdout.read(1) != b'R':
            raise RuntimeError('child readiness missing')
        child.stdout.close()
        if member in ('zombie', 'reaped', 'threaded'):
            deadline = time.monotonic() + 2
            while pathlib.Path('/proc', str(child.pid), 'stat').read_text().rsplit(')', 1)[1].split()[0] != 'Z':
                if time.monotonic() >= deadline:
                    raise RuntimeError('child never reached zombie state')
                time.sleep(.005)
        states.append({'pid': child.pid, 'pgid': os.getpgid(child.pid), 'runner': process.pid,
                       'state': pathlib.Path('/proc', str(child.pid), 'stat').read_text().rsplit(')', 1)[1].split()[0]})
        if mode == 'reaped':
            child.wait(timeout=2)
    return process
subprocess.Popen = spawn
try:
    result = batch.main(sys.argv[4:])
finally:
    terminal_codes = [child.poll() for child in children]
    for child in children:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=2)
    pathlib.Path(state_path).write_text(json.dumps({'children': states, 'terminal_codes': terminal_codes, 'all_reaped': all(
        not pathlib.Path('/proc', str(child.pid)).exists() for child in children)}))
raise SystemExit(result)
'''
    ps = w.fixtures / 'ps'
    if mode in ('ps-denied', 'ps-malformed', 'ps-empty'):
        ps.write_text('#!/bin/sh\n' + {'ps-denied': 'exit 1\n', 'ps-malformed': 'echo malformed\n',
                                       'ps-empty': 'exit 0\n'}[mode])
        ps.chmod(0o700)
    state_path = w.root / ('group-' + mode + '.json')
    try:
        receipt = w.run([sys.executable, '-c', script, str(w.scripts), mode, str(state_path),
                         '--manifest', str(manifest), '--history-exclusions', str(w.history),
                         '--journal', str(output / 'journal.jsonl'), '--evidence-dir', str(output),
                         '--deadline-seconds', '30', '--candidate-timeout-seconds', '10'])
    finally:
        if ps.exists():
            ps.unlink()
    states = json.loads(state_path.read_text())
    w.check(states['all_reaped'] and all(row['pgid'] == row['runner'] for row in states['children']),
            'group_children_owned_and_reaped:' + mode)
    journal = [json.loads(line) for line in (output / 'journal.jsonl').read_text().splitlines()]
    expected_count = 2 if mode in ('zombie', 'reaped') else 1
    w.check(bool(journal) and all(row['exit_code'] == 2 and row['receipt'] == {
        'decision': 'refused', 'reason': 'gate:retention-age'} for row in journal),
        'group_ordinary_refusals:' + mode)
    if mode in ('zombie', 'reaped'):
        w.check(receipt['exit_code'] == 0 and len(journal) == 2 and all(row['error'] is None for row in journal)
                and json.loads(receipt['stdout']) == {'invoked': 2, 'remaining': 0, 'stop_reason': 'complete'},
                'exited_group_members_allow_next_row:' + mode)
    else:
        w.check(receipt['exit_code'] == 3 and len(journal) == 1 and journal[0]['error'].startswith('runner_group_residue:')
                and not (output / 'attempts/2').exists(), 'live_or_unknown_group_halts:' + mode)
    w.check(all(code in (0, -9) for code in states['terminal_codes']), 'no_live_child_needed_witness_rescue:' + mode)
    w.check(all((output / 'attempts' / str(index) / 'ack.json').is_file()
                for index in range(1, expected_count + 1)), 'group_terminal_rows_acknowledged:' + mode)
    w.check(all(Path(row['candidate']).is_dir() for row in rows), 'group_candidates_preserved:' + mode)


def b3(w: Witness) -> None:
    for mode in ('zombie', 'reaped'):
        batch_group(w, mode)


def b4(w: Witness) -> None:
    for mode in ('threaded', 'live', 'mixed', 'ps-denied', 'ps-malformed', 'ps-empty'):
        batch_group(w, mode)


def b5(w: Witness) -> None:
    import base64
    busy = 'Error (503): {"detail":"census_database_busy"}'
    deadline = 'Error (503): {"detail":"census_database_deadline"}'
    cases = [
        ([busy, busy], 'authoritative_task_unavailable'),
        ([deadline, None], 'gate:retention-age'),
        ([busy.replace('503', '502')], 'authoritative_task_unavailable'),
        ([busy.replace('busy', 'busy_extra')], 'authoritative_task_unavailable'),
    ]
    rows = [w.candidate(f'TASK-{i}', dt.datetime.now(dt.timezone.utc).isoformat())
            for i in range(1, len(cases) + 1)]
    w.replies['errors'] = {f'TASK-{i}': errors for i, (errors, _) in enumerate(cases, 1)}
    w.sync()
    fixture = w.fixtures / 'happyranch'
    fixture.write_text(f"""#!{sys.executable}
import json, os, pathlib, sys
assert sys.argv[1] == 'recall'
task = sys.argv[-1]
reply = json.loads(pathlib.Path(os.environ['WITNESS_REPLIES']).read_text())
counter = pathlib.Path(os.environ['WITNESS_COUNT'] + task)
i = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(i+1))
message = reply['errors'][task][i]
print(message or json.dumps(reply['tasks'][task]))
sys.exit(int(bool(message)))
""")
    manifest = w.write(w.root / 'manifest.json', [dict(
        candidate=row['candidate'], containing=row['containing'], kind=row['kind'], allocated_bytes=0,
    ) for row in rows])
    output = w.workspace / 'output/TASK-actor/batch'
    receipt = w.run([sys.executable, str(w.scripts / 'run_cleanup_batch.py'),
                     '--manifest', str(manifest), '--history-exclusions', str(w.history),
                     '--journal', str(output / 'journal.jsonl'), '--evidence-dir', str(output),
                     '--deadline-seconds', '30', '--candidate-timeout-seconds', '10'])
    journal = [json.loads(line) for line in (output / 'journal.jsonl').read_text().splitlines()]
    w.check(receipt['exit_code'] == 0 and len(journal) == len(cases), 'B5_batch_complete')
    for i, (errors, reason) in enumerate(cases, 1):
        attempt = output / 'attempts' / str(i)
        inputs = json.loads((attempt / 'terminal-native.json').read_text())['native_inputs']
        captures = [json.loads(base64.b64decode(item['bytes_base64'])) for item in inputs
                    if item['name'].endswith('.native.json') and not item['name'].startswith('.')]
        w.check(len(captures) == len(errors) == int(Path(str(w.counter) + f'TASK-{i}').read_text()),
                f'B5_attempts_and_distinct_native_receipts_{i}')
        for capture, error in zip(captures, errors):
            w.check(capture['exit_code'] == int(bool(error)) and capture['error'] is None
                    and (capture['stdout'] == error + '\n' if error else
                         json.loads(capture['stdout']) == w.records[f'TASK-{i}']), f'B5_stream_{i}')
        w.check(journal[i-1]['receipt'] == {'decision': 'refused', 'reason': reason}
                and journal[i-1]['exit_code'] == 2 and (attempt / 'ack.json').exists(), f'B5_refusal_{i}')


def t4(w: Witness) -> None:
    busy = 'Error (503): {"detail":"census_database_busy"}'
    inventory = w.inventory([w.candidate('TASK-1')])
    for name, replies in (
        ('owner-recover', [busy, None, None]),
        ('owner-repeat', [busy, busy]),
        ('owner-unavailable', [busy.replace('census_database_busy', 'cleanup_census_unavailable')]),
    ):
        w.replies['owner_errors'] = replies
        w.sync()
        receipt, report = w.prepare(inventory, name)
        recovered = name == 'owner-recover'
        w.check(receipt['exit_code'] == (0 if recovered else 2)
                and report['state'] == ('prepared_nonempty' if recovered else 'incomplete')
                and len(report['manifest']) == len(report['rows']) == int(recovered)
                and not json.loads(w.reply.read_text())['owner_errors'], 'T4_' + name)
        if len(replies) == 1:
            w.check('owner_attempts' not in report, 'T4_owner_no_expanded_retry')
        else:
            first, second = report['owner_attempts']
            gap = dt.datetime.fromisoformat(second['started_at']) - dt.datetime.fromisoformat(first['ended_at'])
            w.check(gap >= dt.timedelta(milliseconds=300) and first['stdout'] == busy + '\n'
                    and first['argv'] == second['argv'] == ['happyranch', 'recall', '--org', 'fixture', 'TASK-actor']
                    and second['exit_code'] == int(not recovered)
                    and (not recovered or report['receipts'][0] == second), 'T4_receipts_' + name)
    for name, replies in (
        ('lookalike', [busy.replace('busy', 'busy_extra')]),
        ('recover', [busy, None]),
        ('repeat', [busy, busy]),
        ('deadline', [busy.replace('busy', 'deadline'), None]),
        ('unavailable', [busy.replace('census_database_busy', 'cleanup_census_unavailable'), None]),
    ):
        w.replies['owner_errors'] = [None, *replies]
        w.sync()
        start = w.log.stat().st_size
        receipt, report = w.prepare(inventory, name)
        row, = report['rows']
        recovered = replies[-1] is None
        w.check(receipt['exit_code'] == (0 if recovered else 2)
                and len(report['manifest']) == int(recovered)
                and (row['reason'] == 'prepared' if recovered else row['reason'].startswith('fresh_recall_failed:'))
                and not json.loads(w.reply.read_text())['owner_errors'], 'T4_manifest_' + name)
        if name == 'lookalike':
            calls = [json.loads(line) for line in w.log.read_bytes()[start:].splitlines()]
            w.check([call for call in calls if call[:2] == ['happyranch', 'recall'] and call[-1] == 'TASK-1']
                    == [['happyranch', 'recall', '--org', 'fixture', 'TASK-1']]
                    and 'recall_attempts' not in row, 'T4_lookalike_single_call_no_retry_receipts')
        if len(replies) == 2:
            first, second = row['recall_attempts']
            gap = dt.datetime.fromisoformat(second['started_at']) - dt.datetime.fromisoformat(first['ended_at'])
            w.check(gap >= dt.timedelta(milliseconds=300) and first['stdout'] == replies[0] + '\n'
                    and first['argv'] == second['argv'] and second['exit_code'] == int(not recovered),
                    'T4_receipts_' + name)


def b7(w: Witness) -> None:
    # One complete, consistent pair of remote reads costs more than five seconds.
    for name, body in {
        'git': r"""case "$1" in
  rev-parse) if [ "$2" = HEAD ]; then printf '%040d\n' 1; else echo task/TASK-1; fi ;;
  remote) echo https://github.com/example/fixture ;;
  ls-remote)
    if [ -n "$WITNESS_LAG" ]; then
      (sleep "$WITNESS_LAG"; echo finished >> "$WITNESS_COUNT"; exit "$WITNESS_EXIT") >/dev/null 2>&1 &
      echo $! >> "$WITNESS_COUNT"
    else
      sleep 2.7
    fi
    echo "$4" >> "$WITNESS_COUNT"; printf '%040d\t%s\n' 1 "$4" ;;
  cat-file|merge-base) exit 0 ;;
  *) exit 91 ;;
esac""",
        'gh': """echo '[{"data":{"repository":{"pullRequests":{"totalCount":0,"nodes":[],"pageInfo":{"hasNextPage":false,"endCursor":null}}}}}]'""",
    }.items():
        fixture = w.fixtures / name
        fixture.write_text('#!/bin/sh\n' + body + '\n')
        fixture.chmod(0o700)
    result = w.run([sys.executable, str(w.scripts / 'worktree_safety.py'), 'preserved',
                    str(w.primary), str(w.primary), 'TASK-1'])
    w.check(result['exit_code'] == 0 and json.loads(result['stdout']) == {'head': '1'.zfill(40), 'preserved': True}
            and w.counter.read_text().splitlines() == ['refs/heads/task/TASK-1'] * 2,
            'B7_both_slow_reads_preserved')
    if sys.platform == 'linux':
        import ctypes
        w.check(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, 'B7_fixture_subreaper')
        # A successful transport closes both pipes before its last child exits.
        for lag, code in (('1', '0'), ('0.1', '0'), ('0.1', '7')):
            w.counter.write_text('')
            result = w.run([sys.executable, str(w.scripts / 'worktree_safety.py'), 'preserved',
                            str(w.primary), str(w.primary), 'TASK-1'],
                           env=dict(w.env, WITNESS_LAG=lag, WITNESS_EXIT=code))
            adopted = []
            try:
                while True:
                    adopted.append(os.waitpid(-1, 0)[0])
            except ChildProcessError:
                pass
            lines = w.counter.read_text().splitlines()
            children = [int(x) for x in lines if x.isdecimal()]
            if lag == '1':
                w.check(result['exit_code'] == 2 and json.loads(result['stdout'])['reason'] == 'unexpected_helper_residue'
                        and len(children) == 1 and adopted == children, 'B7_live_residue_refused')
            elif code != '0':
                w.check(result['exit_code'] == 2 and json.loads(result['stdout'])['reason'] == 'unexpected_helper_residue'
                        and lines.count('finished') == 1 and not adopted, 'B7_failed_child_refused')
            else:
                w.check(result['exit_code'] == 0 and json.loads(result['stdout'])['preserved'] is True
                        and len(children) == lines.count('finished') == 2 and not adopted, 'B7_transient_children_reaped')


def b9(w: Witness) -> None:
    # Run 87 had about 34k rows, mostly web/node_modules, with 3.4 MiB metadata.
    with tempfile.TemporaryDirectory(dir=w.root) as scratch:
        tree = Path(scratch) / 'tree'
        modules = tree / 'web/node_modules/fixture'
        modules.mkdir(parents=True)
        held = w.root / 'held.json'
        argv = [sys.executable, str(w.scripts / 'worktree_safety.py'), 'snapshot',
                str(tree), str(tree), str(w.primary), str(w.workspace)]
        for index in range(34000):
            (modules / f'component-{index:05d}.development.js').touch()
        result = w.run([*argv, str(held)])
        w.check(result['exit_code'] == 0 and 1 << 20 < held.stat().st_size <= 4 << 20
                and len(json.loads(held.read_text())['tree']) == 34004, 'B9_complete_worktree')
        w.check(w.run([*argv, str(held)])['exit_code'] == 0, 'B9_stable_recheck')
        cache = w.root / 'cache.json'
        result = w.run([*argv[:3], str(modules.parent), *argv[4:], str(cache)])
        w.check(result['exit_code'] == 2 and json.loads(result['stdout'])['reason'] == 'snapshot_byte_cap'
                and not cache.exists(), 'B9_cache_still_capped')
        padded = w.root / 'padded.json'
        padded.write_bytes(held.read_bytes().ljust((4 << 20) + 1))
        result = w.run([*argv, str(padded)])
        w.check(result['exit_code'] == 2 and json.loads(result['stdout'])['reason'] == 'snapshot_byte_cap',
                'B9_oversized_held_refused')
        (modules / 'changed').touch()
        w.check(w.run([*argv, str(held)])['exit_code'] == 3, 'B9_dependency_drift')
        for index in range(5000):
            (modules / ('x' * 190 + str(index))).touch()
        over = w.root / 'over.json'
        result = w.run([*argv, str(over)])
        w.check(result['exit_code'] == 2 and json.loads(result['stdout'])['reason'] == 'snapshot_byte_cap'
                and not over.exists(), 'B9_over_cap_refused')


def b8(w: Witness) -> None:
    # Stop at the real peer join. Empty history must still require report-only.
    fixture = w.fixtures / 'happyranch'
    fixture.write_text(f"""#!{sys.executable}
import json, os, pathlib, sys
if sys.argv[1] == 'audit':
    print('[]')
    sys.exit(0)
assert sys.argv[1] == 'tasks' and '--cleanup-census' in sys.argv
p = pathlib.Path(os.environ['WITNESS_REPLIES'])
replies = json.loads(p.read_text())
message = replies.pop(0)
p.write_text(json.dumps(replies))
print(message or '[]')
sys.exit(int(bool(message)))
""")
    unavailable = 'Error (503): {"detail":"cleanup_census_unavailable"}'
    for name, replies in (('lookalike', [unavailable.replace('unavailable', 'unavailable_extra')]),
                          ('recover', [unavailable, None]), ('repeat', [unavailable, unavailable])):
        attempt = w.root / name
        attempt.mkdir()
        w.write(w.reply, replies)
        result = w.run(['bash', '-c', 'source "$1"; _wc_join', 'join', str(w.scripts / 'run_cleanup_candidate.sh')],
                       env=dict(w.env, WC_TMP=str(attempt), WC_ATTEMPT=str(attempt)))
        expected = 'report_only_ordinal:0' if replies[-1] is None else 'peer_history_unavailable'
        w.check(result['exit_code'] == 2 and json.loads(result['stdout'])['reason'] == expected
                and json.loads(w.reply.read_text()) == [], 'B8_join_' + name)
        captures = sorted(attempt.glob('peer-tasks-1*.native.json'))
        w.check([json.loads(path.read_text())['stdout'] for path in captures]
                == [(message or '[]') + '\n' for message in replies], 'B8_captures_' + name)


def n1(w: Witness) -> None:
    # RealProc over synthetic proc files. Hard links give the inherited file
    # a different pathname but the same kernel identity as a candidate child.
    import mmap
    from unittest.mock import patch

    sys.dont_write_bytecode = True
    sys.path.insert(0, str(w.scripts))
    import check_path_use as scanner
    target = w.evidence / 'tree'
    target.mkdir()
    child = target / 'file'
    child.touch()
    alias = w.evidence / 'alias'
    os.link(child, alias)
    device = target.stat().st_dev
    major, minor = os.major(device), os.minor(device)
    dev = f'{major}:{minor}'
    proc = w.root / 'proc'
    thread = proc / '42/task/42'
    (thread / 'fd').mkdir(parents=True)
    (thread / 'ns').mkdir()
    (proc / '1/ns').mkdir(parents=True)
    (proc / '1/comm').write_text('systemd\n')
    (proc / '1/stat').write_text('1 (systemd) S 0 ' + '0 ' * 15 + '1 0 1\n')
    (proc / '1/status').write_text('Name:\tsystemd\nPid:\t1\nTgid:\t1\nUid:\t0 0 0 0\nState:\tS (sleeping)\n')
    (proc / '1/ns/mnt').symlink_to('mnt:[1]')
    (proc / '1/ns/pid').symlink_to('pid:[1]')
    (proc / '99/ns').mkdir(parents=True)
    (proc / '99/ns/pid').symlink_to('pid:[1]')
    (proc / '99/ns/mnt').symlink_to('mnt:[1]')
    (thread / 'ns/mnt').symlink_to('mnt:[2]')
    (thread / 'ns/user').symlink_to('user:[3]')
    for path in (proc / '42', thread):
        (path / 'stat').write_text('42 (worker) S 0 ' + '0 ' * 15 + '1 0 123\n')
        (path / 'status').write_text('Name:\tworker\nPid:\t42\nTgid:\t42\nUid:\t1000 1000 1000 1000\nState:\tS (sleeping)\n')
    # Build synthetic mount rows from independent open directories. The
    # test runner's own mountinfo can describe a different, masked view.
    def directory(path: Path) -> tuple[str, str]:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            info = Path(f'/proc/self/fdinfo/{fd}').read_text()
            ident, = [line.split()[1] for line in info.splitlines() if line.startswith('mnt_id:')]
            device = path.stat().st_dev
            return ident, f'{os.major(device)}:{os.minor(device)}'
        finally:
            os.close(fd)

    tmpfs = Path('/dev/shm')
    root_id, tmpdev = directory(tmpfs)
    pts = Path('/dev/pts')
    pts_id, ptsdev = directory(pts)
    (thread / 'root').symlink_to(tmpfs)
    (thread / 'exe').symlink_to(sys.executable)
    (thread / 'maps').touch()
    host = f'1 0 {dev} / / rw - ext4 /dev/test rw\n6 1 0:6 / /proc rw - proc proc rw\n'
    other = f'{root_id} 0 {tmpdev} / / rw - tmpfs tmpfs rw\n'
    pts_mount = f'{pts_id} {root_id} {ptsdev} / /dev/pts rw - devpts devpts rw\n'
    mount = f'3 {root_id} {dev} /usr /usr ro - ext4 /dev/test ro\n'
    cache = '/etc/ld.so.cache'
    deleted = mount.replace('/usr /usr', f'{cache}//deleted {cache}')
    parent_alias = w.root / 'parent-alias'
    parent_alias.symlink_to(target.parent)
    parent_id, _ = directory(parent_alias)

    # Keep the foreign view disjoint and the host table stable on every read.
    base = f'11 0 {dev} / / rw - ext4 /dev/test rw\n'
    lower = '12 11 0:6 / /proc rw - proc proc rw\n'
    upper = '13 12 0:7 / /proc rw - proc proc rw\n'
    population = {
        'single-proc': (lower, 1, None),
        'single-none': (lower.replace('proc proc', 'proc none'), 1, None),
        'proc-none': (lower + upper.replace('proc proc', 'proc none'), 2, 'proc_multiple'),
        'none-proc': (lower.replace('proc proc', 'proc none') + upper, 2, 'proc_multiple'),
        'proc-procfs': (lower + upper.replace('proc proc', 'proc procfs'), 2, 'proc_multiple'),
        'procfs-proc': (lower.replace('proc proc', 'proc procfs') + upper, 2, 'proc_multiple'),
        'proc-proc': (lower + upper, 2, 'proc_multiple'),
        'proc-elsewhere': (lower + '13 11 0:7 / /other rw - proc none rw\n', 2, 'proc_multiple'),
        'proc-tmpfs': (lower + upper.replace('proc proc', 'tmpfs tmpfs'), 1, 'proc_overmount'),
        'tmpfs-proc': (lower.replace('proc proc', 'tmpfs tmpfs') + upper, 1, 'proc_overmount'),
        'proc-pid-mask': (lower + '13 12 0:7 / /proc/42/fd rw - tmpfs tmpfs rw\n', 1, 'proc_overmount'),
        'wrong-point': (lower.replace('/proc ', '/other '), 1, 'proc_mountpoint'),
        'wrong-root': (lower.replace('/ /proc', '/sub /proc'), 1, 'proc_root'),
        'no-proc': ('', 0, 'proc_missing'),
        'bad-host-row': (lower + '13 11 0:7 / /other rw - tmpfs tmpfs\n', None, 'mountinfo_malformed'),
    }
    failures = []
    held = w.evidence / 'outside'
    held.touch()
    real_stat = os.stat
    real_open = open

    def faulting_open(path, *args, **kwargs):
        if name == 'foreign-fdinfo-denied' and str(path).startswith('/proc/self/fdinfo/'):
            raise PermissionError(errno.EACCES, 'denied')
        return real_open(path, *args, **kwargs)

    def faulting_stat(path, *args, **kwargs):
        if name == 'foreign-root-denied' and path == f'{thread}/root{target}':
            raise PermissionError(errno.EACCES, 'denied')
        if name == 'foreign-object-errors' and path in (f'{thread}/cwd', f'{thread}/fd/6'):
            raise PermissionError(errno.EACCES, 'denied')
        return real_stat(path, *args, **kwargs)

    for name, local, remote in (
        *((name, base + rows, other + mount) for name, (rows, _, _) in population.items()),
        ('disjoint', host, other + mount),
        ('deleted-root', host, other + deleted),
        ('deleted-point', host, other + mount.replace('/usr ro', '/usr//deleted ro')),
        ('deleted-ancestor', host, other + deleted.replace(cache, str(target.parent), 1)),
        ('deleted-child', host, other + deleted.replace(cache, str(child), 1)),
        ('workspace-bind', host, other + mount.replace('/usr ', str(target) + ' ', 1)),
        ('bad-root', host, other + mount.replace('/usr ', '/etc//usr ', 1)),
        ('bad-prefix', host, other + deleted.replace(cache, '/etc/../usr', 1)),
        ('double-suffix', host, other + deleted.replace('//deleted', '//deleted//deleted')),
        ('extra-slash', host, other + deleted.replace('//deleted', '///deleted')),
        ('host-stack', host + '7 1 0:7 / /proc/misc rw - autofs systemd rw\n'
         '8 7 0:8 / /proc/misc rw - binfmt_misc binfmt_misc rw\n'
         '9 1 0:5 mnt:[123] /run/ns rw - nsfs nsfs rw\n', other + mount),
        ('cap', host, other + 'x' * (1 << 20)),
        ('orphan', host, other + mount.replace(f'3 {root_id}', '3 8')),
        ('cycle', host, other + mount.replace(f'3 {root_id}', '3 3')),
        ('stacked', host, other + mount + mount.replace(f'3 {root_id}', '4 3')),
        ('bad-options', host, other.replace('rw -', 'rw bogus -')),
        ('bad-maps', host, other), ('short-maps', host, other),
        ('tree-change', host, other), ('bad-device', host, other.replace(tmpdev, '0:0')),
        ('root-consistent', host, other + pts_mount),
        ('root-device', host, other.replace(tmpdev, '0:999' if tmpdev != '0:999' else '0:998') + pts_mount),
        ('root-mount', host, f'2 0 {tmpdev} / / rw - tmpfs tmpfs rw\n'
         f'{root_id} 2 {tmpdev} / /alias rw - tmpfs tmpfs rw\n' + pts_mount.replace(f' {root_id} ', ' 2 ')),
        ('parent-fd', host, other + mount), ('ancestor-cwd', host, other + mount),
        ('parent-fd-bind', host, other + mount.replace('3 ', parent_id + ' ', 1)),
        ('proc-stacked-after-context', host, other),
        ('bind-gone-after-context', host + f'5 1 {dev} /other {target} rw - ext4 /dev/test rw\n', other),
        ('unreadable-fd', host, other), ('foreign-root-denied', host, other),
        ('foreign-object-errors', host, other), ('foreign-fdinfo-denied', host, other),
        ('ancestor', host, other + mount.replace('/usr ', '/ ', 1)),
        ('descendant', host, other + mount.replace('/usr ', str(child) + ' ', 1)),
        ('overlay', host, other.replace('tmpfs', 'overlay')),
        ('bind', host + f'5 1 {dev} /other {target} rw - ext4 /dev/test rw\n', other),
        ('unknown-device', host.replace(dev, '8:999'), other),
        ('malformed', host, other + 'bad\n'), ('short', host, other.rstrip()),
        ('changed', host, other), ('host-changed', host, other), ('missing', host, ''),
        ('mapping', host, other), ('inherited', host, other), ('reachable-hit', host, other + mount.replace('/usr ', '/ ', 1)),
    ):
        (proc / '99/mountinfo').write_text(local)
        if (thread / 'cwd').is_symlink():
            (thread / 'cwd').unlink()
        cwd = pts if name.startswith('root-') else tmpfs
        (thread / 'cwd').symlink_to(target.parent.parent if name == 'ancestor-cwd' else cwd)
        if name == 'ancestor-cwd':
            w.check((thread / 'cwd' / target.parent.name / 'tree/file').samefile(child), 'N1_cwd_reaches_child')
        if name in ('parent-fd', 'parent-fd-bind'):
            (thread / 'fd/6').symlink_to(parent_alias)
            w.check((thread / 'fd/6/tree/file').samefile(child), 'N1_alias_reaches_child_' + name)
        elif name == 'foreign-object-errors':
            (thread / 'fd/6').symlink_to(held)
        elif (thread / 'fd/6').is_symlink():
            (thread / 'fd/6').unlink()
        if remote:
            (thread / 'mountinfo').write_text(remote)
        else:
            (thread / 'mountinfo').unlink()
        (thread / 'maps').write_text(
            f'1000-2000 r--p 00000000 {major:x}:{minor:x} {child.stat().st_ino} /alias\n' if name == 'mapping' else '')
        if name == 'bad-maps':
            (thread / 'maps').write_text('malformed\n')
        if name == 'short-maps':
            (thread / 'maps').write_text('1000-2000 r--p 00000000 00:00 0')
        if name == 'unreadable-fd':
            (thread / 'fd/3').symlink_to(w.root / 'missing')
        elif (thread / 'fd/3').is_symlink():
            (thread / 'fd/3').unlink()
        if name == 'inherited':
            (thread / 'fd/4').symlink_to(alias)
        elif (thread / 'fd/4').is_symlink():
            (thread / 'fd/4').unlink()
        if name == 'reachable-hit':
            (thread / 'fd/5').symlink_to(child)
        source = scanner.RealProc(str(proc))
        read = source.read_text
        host_reads = 0

        def changing(pid: str, rel: str, limit: int) -> scanner.Outcome:
            nonlocal host_reads
            value = read(pid, rel, limit)
            if pid == '99' and rel == 'mountinfo':
                host_reads += 1
                if name == 'proc-stacked-after-context' and host_reads == 1:
                    (proc / pid / rel).write_text(host + '7 6 0:7 / /proc rw - proc proc rw\n')
                elif name == 'bind-gone-after-context' and host_reads == 1:
                    (proc / pid / rel).write_text(host)
                elif name == 'host-changed' and host_reads == 2:
                    (proc / pid / rel).write_text(host + '7 1 0:7 / /other rw - tmpfs tmpfs rw\n')
            elif name == 'tree-change' and rel.endswith('/maps'):
                (target / 'new').touch()
            elif name == 'changed' and rel.endswith('mountinfo') and pid == '42':
                with (proc / pid / rel).open('a') as stream:
                    stream.write(mount)
            return value

        source.read_text = changing
        with patch.object(os, 'stat', faulting_stat), patch('builtins.open', faulting_open):
            result = scanner.scan(target, proc=source, self_pid=99, agent_uid=1000)
        if name.endswith('-after-context'):
            w.check(host_reads >= 2 and result.coverage['host_context']['ok'], 'N1_initial_host_gate_' + name)
        if name in population:
            _, count, reason = population[name]
            context = result.coverage['host_context']
            ok = (context['ok'] == (reason is None)
                  and (count is None or context['proc_mounts'] == count))
            if reason is None:
                ok = ok and result.state == 'clear_observation' and not context['stacked']
            else:
                ok = ok and result.state == 'unknown' and 'host_context_unestablished:' + reason in result.reasons
        elif name in ('disjoint', 'deleted-root', 'host-stack', 'root-consistent'):
            ok = result.state == 'clear_observation'
        elif name in ('inherited', 'mapping', 'reachable-hit'):
            expected = {'inherited': 'fd_inode', 'mapping': 'maps', 'reachable-hit': 'fd'}[name]
            ok = result.state == 'blocked' and any(hit['kind'] == expected for hit in result.hits)
        elif name in ('foreign-root-denied', 'foreign-object-errors', 'foreign-fdinfo-denied'):
            fields = {'foreign-root-denied': {'root'}, 'foreign-object-errors': {'cwd', 'fd/6'},
                      'foreign-fdinfo-denied': {'cwd', 'root'}}[name]
            reason = 'mnt_ns_path_unverified:42:42'
            gaps = [row for row in result.to_json()['cycles'] if row['phase'] == 'process_gap']
            ok = (result.state == 'unknown' and result.reasons == [reason]
                  and result.coverage['mnt_ns_path_unverified'] == 1
                  and {(row['field'], row['errno']) for row in gaps if row['reason'] == reason}
                  == {(field, errno.EACCES) for field in fields})
        else:
            ok = result.state == 'unknown' and 'mnt_ns_path_unverified:42:42' in result.reasons
        if not ok:
            failures.append((name, result.state, result.reasons))
        else:
            w.check(ok, 'N1_' + name)
    # The foreign FD is already open when an unrelated host group grows.
    (proc / '99/mountinfo').write_text(host)
    (thread / 'fd/5').unlink()
    (thread / 'mountinfo').write_text(other)
    local_group = proc / '32'
    leader = local_group / 'task/32'
    joining = local_group / 'task/33'
    shutil.copytree(thread, leader, symlinks=True)
    (leader / 'ns/mnt').unlink()
    (leader / 'ns/mnt').symlink_to('mnt:[1]')
    for path in (local_group, leader):
        (path / 'status').write_text((thread / 'status').read_text().replace('42', '32'))
    (thread / 'fd/6').symlink_to(held)
    for name in ('refresh-stable', 'refresh-hardlink', 'refresh-bind'):
        for path in (local_group, leader):
            (path / 'stat').write_text('32 (worker) S 0 ' + '0 ' * 15 + '1 0 123\n')
        source = scanner.RealProc(str(proc))
        read = source.read_text
        leader_reads = maps_reads = 0

        def mixed(pid: str, rel: str, limit: int) -> scanner.Outcome:
            nonlocal leader_reads, maps_reads
            value = read(pid, rel, limit)
            if pid == '32' and rel == 'stat':
                leader_reads += 1
                if leader_reads == 6:
                    shutil.copytree(leader, joining, symlinks=True)
                    (joining / 'status').write_text((leader / 'status').read_text().replace('Pid:\t32', 'Pid:\t33'))
                    for tid, path in ((32, local_group), (32, leader), (33, joining)):
                        (path / 'stat').write_text(f'{tid} (worker) S 0 ' + '0 ' * 15 + '2 0 123\n')
            if pid == '32' and rel == 'task/33/maps':
                maps_reads += 1
                if maps_reads == 1 and name == 'refresh-hardlink':
                    os.link(held, target / 'late')
                if maps_reads == 1 and name == 'refresh-bind':
                    (thread / 'mountinfo').write_text(other + mount.replace('/usr ', f'{target} ', 1))
            return value

        source.read_text = mixed
        with held.open() as opened:
            result = scanner.scan(target, proc=source, self_pid=99, agent_uid=1000)
            ok = maps_reads == 2 and os.path.samefile(opened.fileno(), thread / 'fd/6')
            if name == 'refresh-hardlink':
                ok = ok and os.path.samefile(opened.fileno(), target / 'late')
                (target / 'late').unlink()
        if name == 'refresh-stable':
            ok = ok and result.state == 'clear_observation'
        else:
            ok = ok and result.state == 'unknown' and result.reasons == ['mnt_ns_path_unverified:42:42']
        if not ok:
            failures.append((name, result.state, result.reasons))
        else:
            w.check(ok, 'N1_' + name)
        joining.rename(w.root / name)
    (thread / 'fd/6').unlink()
    (thread / 'ns/mnt').unlink()
    (thread / 'ns/mnt').symlink_to('mnt:[1]')

    # Both groups now share the host view. Only 32 grows or exits. Group 42
    # retains an object whose only surviving name may be inside the tree.
    for path in (leader, thread):
        (path / 'root').unlink()
        (path / 'root').symlink_to('/')

    def grow(count: int) -> None:
        for tid in (32, *range(100, 99 + count)):
            member = local_group / 'task' / str(tid)
            if not member.exists():
                shutil.copytree(leader, member, symlinks=True)
                (member / 'status').write_text((leader / 'status').read_text().replace('Pid:\t32', f'Pid:\t{tid}'))
            (member / 'stat').write_text(f'{tid} (worker) S 0 ' + '0 ' * 15 + f'{count} 0 123\n')
        (local_group / 'stat').write_text((leader / 'stat').read_text())

    exits = ((size, 0, stage, reverse) for size in (1, 53)
             for stage in ('classified', 'mount', 'last') for reverse in (False, True))
    for start, end, stage, reverse in ((1, 2, 'grow', False), (53, 87, 'grow', False), *exits):
        modes = ('fd', 'maps', 'outside')
        # Exercise incomplete proof after the holder goes first, when no
        # further peer census can discover the newly added hard link.
        if stage == 'last' and reverse and start == 53:
            modes += ('fd-denied', 'maps-denied', 'drift')
        for mode in modes:
            name = f'mixed-{mode}-{start}-{end}'
            if not end:
                order = 'holder-first' if reverse else 'peer-first'
                name = f'exit-{stage}-{order}-{mode}-{start}'
            grow(start)
            outside = w.evidence / 'open-name'
            remaining = (target if mode in ('fd', 'maps') else w.evidence) / 'remaining'
            opened = outside.open('x+b')
            opened.write(b'x')
            opened.flush()
            handle = Path(f'/proc/self/fd/{opened.fileno()}')
            os.link(outside, remaining)
            outside.unlink()
            label = os.readlink(handle)
            if not (handle.samefile(remaining) and handle.stat().st_nlink == 1 and label == f'{outside} (deleted)'):
                raise AssertionError('unexpected mixed-group object')
            if mode != 'maps':
                (thread / 'fd/6').symlink_to(handle)
            if mode != 'fd':
                options = {'trackfd': False} if sys.version_info >= (3, 13) else {}
                mapping = mmap.mmap(opened.fileno(), 1, access=mmap.ACCESS_READ, **options)
                row, = (line for line in Path('/proc/self/maps').read_text().splitlines() if line.endswith(label))
                (thread / 'maps').write_text(row + '\n')
            if mode == 'maps':
                opened.close()
            source = scanner.RealProc(str(proc))
            read, readlink, stat_link = source.read_text, source.readlink, source.stat_link
            list_pids, listdir = source.list_pids, source.listdir
            retired_group = w.root / 'retired-peer'
            enumerations = censuses = 0
            host_reads = 0
            checked = set()

            def mixed_pids(limit: int) -> scanner.Outcome:
                nonlocal enumerations
                enumerations += 1
                # The first enumeration has been classified before the next one.
                if stage == 'classified' and enumerations == 2:
                    local_group.rename(retired_group)
                value = list_pids(limit)
                if reverse:
                    value.value.reverse()
                return value

            def mixed_census(pid: str, rel: str, limit: int) -> scanner.Outcome:
                nonlocal censuses
                if pid == '32' and rel == 'task':
                    censuses += 1
                    # Two collection passes, one unchanged probe, then the final pair.
                    if stage == 'last' and censuses == 5:
                        local_group.rename(retired_group)
                        if mode == 'drift':
                            os.link(remaining, target / 'late')
                return listdir(pid, rel, limit)

            def mixed_read(pid: str, rel: str, limit: int) -> scanner.Outcome:
                nonlocal host_reads
                value = read(pid, rel, limit)
                if pid == '99' and rel == 'mountinfo':
                    host_reads += 1
                    if host_reads == 2 and stage == 'grow':
                        grow(end)
                    elif host_reads == 2 and stage == 'mount':
                        local_group.rename(retired_group)
                if pid == '42' and rel == 'task/42/maps' and host_reads >= 2:
                    checked.add('maps')
                    if mode == 'maps-denied':
                        return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
                return value

            def mixed_stat(pid: str, rel: str) -> scanner.Outcome:
                if pid == '42' and rel == 'task/42/fd/6' and host_reads >= 2:
                    checked.add('fd')
                    if mode == 'fd-denied':
                        return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
                return stat_link(pid, rel)

            def mixed_link(pid: str, rel: str) -> scanner.Outcome:
                if pid == '42' and rel == 'task/42/fd/6':
                    return scanner.Outcome(scanner.OK, os.readlink(handle))
                return readlink(pid, rel)

            source.list_pids = mixed_pids
            source.listdir = mixed_census
            source.read_text = mixed_read
            source.stat_link = mixed_stat
            source.readlink = mixed_link
            result = scanner.scan(target, proc=source, self_pid=99, agent_uid=1000)
            if end:
                ok = host_reads == 3 and len(list((local_group / 'task').iterdir())) == end
            else:
                ok = (retired_group.exists() and not local_group.exists()
                      and result.coverage['exited'] == (1 if stage == 'classified' else start)
                      and len(list((retired_group / 'task').iterdir())) == start)
                retired_group.rename(local_group)
            if mode == 'outside':
                ok = ok and result.state == 'clear_observation' and checked == {'fd', 'maps'}
            elif mode == 'drift':
                ok = (ok and handle.samefile(target / 'late') and result.state == 'unknown'
                      and result.reasons == ['candidate_inodes_unverified']
                      and any(row.get('field') == 'target' for row in result.cycles))
                (target / 'late').unlink()
            elif mode in ('fd-denied', 'maps-denied'):
                field = 'fd/6' if mode == 'fd-denied' else 'maps'
                ok = ok and result.state == 'unknown' and any(
                    row['phase'] == 'process_gap' and row['pid'] == row['tid'] == '42'
                    and row['field'] == field and row['errno'] == errno.EACCES for row in result.cycles)
            else:
                kind = 'fd_inode' if mode == 'fd' else 'maps'
                ok = ok and result.state == 'blocked' and any(
                    hit['pid'] == hit['tid'] == '42' and hit['kind'] == kind and hit['evidence'].rstrip('\n') == label
                    for hit in result.hits)
            if not ok:
                failures.append((name, result.state, result.reasons, sorted(checked)))
            else:
                w.check(ok, 'N1_' + name)
            if mode != 'fd':
                mapping.close()
                (thread / 'maps').write_text('')
            if mode != 'maps':
                (thread / 'fd/6').unlink()
                opened.close()
            remaining.unlink()
            for member in (local_group / 'task').iterdir():
                if member != leader:
                    member.rename(w.root / f'{name}-{member.name}')
    local_group.rename(w.root / 'host-group')
    (thread / 'root').unlink()
    (thread / 'root').symlink_to(tmpfs)

    # Change the host group's membership between collection and admission.
    # The real proc reader sees updated stat counts and private task files.
    worker = thread.parent / '43'
    parked = w.root / 'parked'
    shutil.copytree(thread, parked, symlinks=True)
    (parked / 'status').write_text((thread / 'status').read_text().replace('Pid:\t42', 'Pid:\t43'))

    def membership(two: bool) -> None:
        if two and not worker.exists():
            parked.rename(worker)
        elif not two and worker.exists():
            worker.rename(parked)
        for tid, path in ((42, proc / '42'), (42, thread), (43, worker if two else parked)):
            (path / 'stat').write_text(f'{tid} (worker) S 0 ' + '0 ' * 15 + f'{1 + two} 0 123\n')

    refusals = {
        'unstable': 'thread_coverage_frontier_nonconvergent:42',
        'denied': 'maps_denied:42:43',
        'unconfirmed': 'thread_coverage_refresh_missing:43:42',
        'reuse': 'thread_coverage_reuse_or_credentials:42:42',
        'view': 'thread_coverage_view_changed:42:42',
        'gone': 'thread_coverage_leader_gone:42',
        'no-budget': 'thread_coverage_frontier_changed_final:42',
    }
    # A host bind exposes a subdirectory under a different prefix. Model
    # that pathname with a link and independently check the file it reaches.
    src = target / 'src'
    src.mkdir()
    (src / 'keep').touch()
    bind = f'7 1 {dev} {target.parent} {parent_alias} rw - ext4 /dev/test rw\n'
    aliases = ('alias-join', 'alias-leave', 'alias-stable')
    held_objects = ('late-alias-fd', 'late-alias-maps', 'leader-alias-fd', 'late-outside', 'late-object-denied')
    retired = ('group-exit', 'hidden', 'exit-drift', 'zombie-drift')
    late = ('late-join', 'late-fd', 'late-fd-denied', 'late-fd-error-hit',
            'late-file-maps', 'late-anonymous', 'partial-exit', 'maps-error', 'late-short-maps',
            'late-malformed-hit', 'maps-cap', 'late-host-denied', *held_objects, *retired)
    stationary = ('closed-exe-view', 'final-errors', 'alias-stable', 'exit-hit', 'many-errors', 'first-host-denied')
    for name in (*late, 'early-exit', 'exit-hit', 'exit-exe', 'exit-exe-denied', 'first-host-denied',
                 'many-errors', 'denied-exit', 'closed-exe-view',
                 'final-errors', 'join', 'leave', 'new-fd', 'old-maps', 'first-fd', *refusals, *aliases):
        leaving = name in ('leave', 'unconfirmed', 'first-fd', 'alias-leave', 'denied-exit')
        membership(leaving)
        if name == 'zombie-drift':
            for path in (proc / '42', thread):
                (path / 'stat').write_text((path / 'stat').read_text().replace(' S ', ' Z '))
                (path / 'status').write_text((path / 'status').read_text().replace('S (sleeping)', 'Z (zombie)'))
        if name == 'closed-exe-view':
            (thread / 'exe').unlink()
        if name == 'hidden':
            (proc / '99/mountinfo').write_text(host.replace('proc proc rw', 'proc proc rw,hidepid=2'))
        if name == 'maps-error':
            (parked / 'maps').unlink()
            (parked / 'maps').symlink_to('maps')
        if name in aliases:
            (proc / '99/mountinfo').write_text(host + bind)
            for member in (thread, worker if leaving else parked):
                (member / 'root').unlink()
                (member / 'root').symlink_to('/')
            # The parked worker brings its private FD when it joins. For
            # departure and stable membership the leader holds it throughout.
            holder = parked if name == 'alias-join' else thread
            (holder / 'fd/7').symlink_to(parent_alias / target.name / 'src')
        if name == 'first-fd':
            (worker / 'fd/7').symlink_to(child)
        if name == 'exit-hit':
            (thread / 'fd/7').symlink_to(child)
        if name == 'exit-exe':
            (thread / 'exe').unlink()
            for path in (proc / '42', thread):
                (path / 'exe').symlink_to(child)
        if name == 'exit-exe-denied':
            (proc / '42/cgroup').write_text('0::/user.slice/user-1000.slice/session-1.scope\n')
            agent = proc / '44'
            agent.mkdir()
            (agent / 'stat').write_text((proc / '42/stat').read_text().replace('42 (worker)', '44 (ssh-agent)'))
            (agent / 'status').write_text((proc / '42/status').read_text().replace('42', '44').replace('worker', 'ssh-agent'))
            (agent / 'cgroup').write_text('0::/user.slice/user-1000.slice/user@1000.service/app.slice/ssh-agent.service\n')
        if name in held_objects:
            # Only one hard link survives. Capture the real kernel name
            # and object separately, just as proc readlink and stat do.
            outside = w.evidence / 'open-name'
            opened = outside.open('xb')
            opened.write(b'x')
            opened.flush()
            handle = Path(f'/proc/self/fd/{opened.fileno()}')
            remaining = (w.evidence if name == 'late-outside' else target) / 'remaining'
            os.link(outside, remaining)
            outside.unlink()
            label = os.readlink(handle)
            obj = handle.stat()
            if not (handle.samefile(remaining) and obj.st_nlink == 1 and label == f'{outside} (deleted)'):
                raise AssertionError('unexpected held file identity or kernel name')
            tid = '42' if name == 'leader-alias-fd' else '43'
            holder = thread if tid == '42' else parked
            if name != 'late-alias-maps':
                (holder / 'fd/6').symlink_to(handle)
            if name in ('late-alias-maps', 'late-outside'):
                (holder / 'maps').write_text(
                    f'1000-2000 r--p 00000000 {os.major(obj.st_dev):x}:{os.minor(obj.st_dev):x} {obj.st_ino} {label}\n')
        if name == 'many-errors':
            for fd in range(100):
                (thread / 'fd' / str(fd)).touch()
        source = scanner.RealProc(str(proc))
        read = source.read_text
        leader_reads = 0
        host_reads = 0
        readlink = source.readlink
        stat_link = source.stat_link
        through_root = source.stat_through_root
        fd_lookups = 0

        def lookup(view: str, path: str) -> scanner.Outcome:
            nonlocal fd_lookups
            if view == '42/task/43' and path == str(held):
                fd_lookups += 1
                if name == 'late-fd-error-hit':
                    if fd_lookups == 1:
                        (worker / 'fd/7').symlink_to(child)
                    return scanner.Outcome(scanner.ERROR, errno=errno.EIO)
                return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
            return through_root(view, path)

        listdir = source.listdir
        censuses = 0

        def link_churn(pid: str, rel: str) -> scanner.Outcome:
            if name == 'exit-exe-denied' and pid in ('42', '44') and rel == 'exe':
                return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
            if name in held_objects and rel == f'task/{tid}/fd/6':
                return scanner.Outcome(scanner.OK, os.readlink(handle))
            if name == 'denied-exit' and rel == 'task/43/ns/user':
                worker.rename(parked)
                return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
            value = readlink(pid, rel)
            if name == 'closed-exe-view' and rel == 'task/42/exe':
                (thread / 'root').unlink()
                (thread / 'root').symlink_to(pts)
            return value

        def object_churn(pid: str, rel: str) -> scanner.Outcome:
            if name == 'exit-exe-denied' and pid in ('42', '44') and rel == 'exe':
                return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
            if name == 'late-object-denied' and rel == 'task/43/fd/6':
                return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
            value = stat_link(pid, rel)
            if name == 'exit-exe' and pid == '42' and rel == 'exe':
                if value.kind != scanner.OK or not os.path.samestat(value.value, child.stat()):
                    raise AssertionError('missing executable observation')
                (proc / '42').rename(w.root / 'retired')
            return value

        def census_churn(pid: str, rel: str, limit: int) -> scanner.Outcome:
            nonlocal censuses
            if pid == '42' and rel == 'task':
                censuses += 1
                # Two collection reads, unchanged refresh, then the final pair.
                if censuses == 5:
                    (proc / '42/task').rename(w.root / 'workers')
                    (proc / '42/task').symlink_to('task')
                    (proc / '42/stat').rename(w.root / 'leader')
            return listdir(pid, rel, limit)

        def churn(pid: str, rel: str, limit: int) -> scanner.Outcome:
            nonlocal leader_reads, host_reads
            value = read(pid, rel, limit)
            if name == 'exit-exe-denied' and pid == '42' and rel == 'cgroup' and value.kind == scanner.OK:
                (proc / '42').rename(w.root / 'retired')
            if name == 'first-host-denied' and pid == '99' and rel == 'mountinfo':
                host_reads += 1
                if host_reads == 1:
                    return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
            if name in late and pid == '99' and rel == 'mountinfo':
                host_reads += 1
                if name == 'late-host-denied' and host_reads == 3:
                    return scanner.Outcome(scanner.DENIED, errno=errno.EACCES)
                if host_reads == 2:
                    if name in retired:
                        (proc / '42').rename(w.root / 'retired')
                        if name == 'exit-drift':
                            (proc / '99/mountinfo').write_text(host + bind)
                        if name == 'zombie-drift':
                            (proc / '99/mountinfo').write_text(host.replace('proc proc rw', 'proc proc rw,hidepid=2'))
                    elif name == 'partial-exit':
                        (proc / '42/task').rename(w.root / 'workers')
                        (proc / '42/stat').rename(w.root / 'leader')
                    else:
                        membership(True)
                        if name == 'late-fd':
                            (worker / 'fd/7').symlink_to(child)
                        if name in ('late-fd-denied', 'late-fd-error-hit'):
                            (worker / 'fd/6').symlink_to(held)
                        if name == 'late-anonymous':
                            (worker / 'maps').write_text('1000-2000 r--p 00000000 00:00 0\n')
                            (worker / 'fd/6').symlink_to('pipe:[123]')
                        if name == 'late-file-maps':
                            (worker / 'maps').write_text(
                                f'1000-2000 r--p 00000000 {major:x}:{minor:x} {child.stat().st_ino}\n')
                        if name in ('late-short-maps', 'late-malformed-hit', 'maps-cap'):
                            record = f'1000-2000 r--p 00000000 {major:x}:{minor:x} {child.stat().st_ino}'
                            if name != 'late-short-maps':
                                record += f' {child}\n'
                            if name == 'late-malformed-hit':
                                record = 'malformed\n' + record
                            (worker / 'maps').write_text(record)
            if (pid == '42' and rel == 'status'
                    and (name, leader_reads) in (('early-exit', 1), ('denied-exit', 4), ('exit-hit', 6))):
                (proc / '42').rename(w.root / 'retired')
            if pid == '42' and rel == 'stat':
                leader_reads += 1
                # Snapshot, initial identity and two pairs of leader brackets.
                if leader_reads == 6 and name not in stationary and name not in late:
                    membership(not leaving)
                    if name == 'first-fd':
                        (parked / 'fd/7').unlink()
                    if name == 'new-fd':
                        (worker / 'fd/7').symlink_to(child)
                    if name == 'old-maps':
                        (thread / 'maps').write_text(f'1000-2000 r--p 00000000 00:00 0 {child}\n')
                    if name == 'reuse':
                        (thread / 'stat').write_text((thread / 'stat').read_text().replace('123', '456'))
                    if name == 'view':
                        (thread / 'root').unlink()
                        (thread / 'root').symlink_to(pts)
                elif name == 'unstable' and leader_reads == 8:
                    membership(False)
                if name == 'gone' and leader_reads > 6:
                    return scanner.Outcome(scanner.VANISHED)
            if name == 'denied' and rel == 'task/43/maps':
                return scanner.Outcome(scanner.DENIED)
            if name == 'unconfirmed' and rel == 'task/43/stat' and leader_reads >= 6:
                return scanner.Outcome(scanner.DENIED)
            return value

        source.read_text = churn
        if name in ('late-fd-denied', 'late-fd-error-hit'):
            source.stat_through_root = lookup
        if name in ('denied-exit', 'exit-exe-denied', 'closed-exe-view', *held_objects):
            source.readlink = link_churn
        if name in ('exit-exe', 'exit-exe-denied', 'late-object-denied'):
            source.stat_link = object_churn
        if name == 'final-errors':
            source.listdir = census_churn
        bounds = scanner.Bounds(max_enum_passes=5) if name == 'no-budget' else scanner.Bounds()
        if name == 'maps-cap':
            bounds = scanner.Bounds(max_maps_bytes=8)
        result = scanner.scan(target, proc=source, self_pid=99, agent_uid=1000, bounds=bounds)
        gaps = [row for row in result.to_json()['cycles'] if row['phase'] == 'process_gap']
        if name == 'denied-exit':
            (w.root / 'retired').rename(proc / '42')
            ok = (result.state == 'unknown' and result.coverage['exited'] == 2
                  and result.coverage['denied'] == 1 and any(
                      row['tid'] == '43' and row['field'] == 'ns/user' and row['errno'] == errno.EACCES
                      and row['reason'] == 'thread_coverage_namespace_denied:42' for row in gaps))
        elif name == 'closed-exe-view':
            (thread / 'exe').symlink_to(sys.executable)
            (thread / 'root').unlink()
            (thread / 'root').symlink_to(tmpfs)
            drift = [row for row in gaps if row['reason'] == refusals['view']]
            ok = (result.state == 'unknown' and bool(drift)
                  and all(row['errno'] is None and row['field'] != 'exe' for row in drift))
        elif name == 'final-errors':
            (proc / '42/task').unlink()
            (w.root / 'workers').rename(proc / '42/task')
            (w.root / 'leader').rename(proc / '42/stat')
            ok = (result.state == 'unknown' and {('task', errno.ELOOP), ('stat', errno.ENOENT)}
                  <= {(row['field'], row['errno']) for row in gaps if row['pid'] == row['tid'] == '42'})
        elif name == 'exit-exe-denied':
            (w.root / 'retired').rename(proc / '42')
            (proc / '42/cgroup').unlink()
            agent.rename(w.root / 'exempt')
            ok = (result.state == 'unknown' and result.coverage['exited'] == 1
                  and [item['role'] for item in result.exempt] == ['ssh-agent'] and gaps
                  and all(row['pid'] == '42' and row['field'] == 'exe' and row['errno'] == errno.EACCES
                          for row in gaps))
        elif name == 'first-host-denied':
            ok = (host_reads == 2 and result.state == 'unknown'
                  and [(row['pid'], row['field'], row['errno']) for row in gaps] == [('99', 'mountinfo', errno.EACCES)])
        elif name in ('early-exit', 'exit-hit', 'exit-exe'):
            (w.root / 'retired').rename(proc / '42')
            if name == 'exit-exe':
                ok = (result.state == 'blocked' and result.coverage['exited'] == 1 and not result.reasons
                      and any(hit['kind'] == 'exe' and hit['evidence'] == str(child) for hit in result.hits))
                (proc / '42/exe').unlink()
                (thread / 'exe').unlink()
                (thread / 'exe').symlink_to(sys.executable)
            elif name == 'exit-hit':
                ok = (result.state == 'blocked' and any(hit['kind'] == 'fd' for hit in result.hits)
                      and result.coverage['exited'] == 1 and not result.reasons)
                (thread / 'fd/7').unlink()
            else:
                ok = result.state == 'clear_observation' and result.coverage['exited'] == 1
        elif name == 'many-errors':
            ok = (result.state == 'unknown' and result.coverage['errors'] == 100
                  and len(gaps) == 64 and gaps[0]['errno'] == errno.EINVAL
                  and result.cycles[-1]['phase'] == 'process_gaps_truncated')
            for fd in range(100):
                (thread / 'fd' / str(fd)).unlink()
        elif name in retired:
            (w.root / 'retired').rename(proc / '42')
            (proc / '99/mountinfo').write_text(host)
            if name == 'zombie-drift':
                for path in (proc / '42', thread):
                    (path / 'status').write_text((path / 'status').read_text().replace('Z (zombie)', 'S (sleeping)'))
                ok = (result.state == 'unknown' and result.coverage['exited'] == 1
                      and 'host_mount_unverified' in result.reasons)
            elif name == 'group-exit':
                ok = result.state == 'clear_observation' and result.coverage['exited'] == 1 and not gaps
            elif name == 'exit-drift':
                ok = result.state == 'unknown' and 'host_mount_unverified' in result.reasons
            else:
                ok = result.state == 'unknown' and any(row['errno'] == errno.ENOENT for row in gaps)
        elif name == 'partial-exit':
            (w.root / 'workers').rename(proc / '42/task')
            (w.root / 'leader').rename(proc / '42/stat')
            ok = result.state == 'unknown' and any(
                row['pid'] == row['tid'] == '42' and row['comm'] == 'worker'
                and row['starttime'] == '123' and row['errno'] == errno.ENOENT
                and 'vanished' in row['reason'] for row in gaps)
        elif name == 'late-join':
            ok = worker.exists() and result.state == 'clear_observation' and not gaps
        elif name == 'late-host-denied':
            ok = (worker.exists() and host_reads == 3 and result.state == 'unknown'
                  and result.reasons == ['host_mount_unverified']
                  and [(row['pid'], row['field'], row['errno']) for row in gaps] == [('99', 'mountinfo', errno.EACCES)])
        elif name in held_objects:
            ok = worker.exists() and host_reads == 3
            if name == 'late-outside':
                if not (ok and result.state == 'clear_observation' and not gaps):
                    failures.append(('late-outside-stable', result.state, result.reasons))
                    ok = False
                # Observe the same outside object again, this time adding a
                # candidate name after the renewed inventory has been taken.
                membership(False)
                host_reads = 0
                source = scanner.RealProc(str(proc))
                read = source.read_text
                readlink = source.readlink
                source.readlink = link_churn

                def add_link(pid: str, rel: str, limit: int) -> scanner.Outcome:
                    value = churn(pid, rel, limit)
                    if rel == 'task/43/maps' and not (target / 'late').exists():
                        os.link(remaining, target / 'late')
                    return value

                source.read_text = add_link
                result = scanner.scan(target, proc=source, self_pid=99, agent_uid=1000)
                ok = (ok and host_reads == 3 and handle.samefile(target / 'late')
                      and result.state == 'unknown' and result.reasons == ['candidate_inodes_unverified'])
                (target / 'late').unlink()
            elif name == 'late-object-denied':
                ok = ok and result.state == 'unknown' and len(result.reasons) == 1 and any(
                    row['tid'] == tid and row['field'] == 'fd/6' and row['errno'] == errno.EACCES for row in gaps)
            else:
                kind = 'maps' if name == 'late-alias-maps' else 'fd_inode'
                ok = ok and result.state == 'blocked' and any(
                    hit['tid'] == tid and hit['kind'] == kind and hit['evidence'].rstrip('\n') == label
                    for hit in result.hits)
            if name != 'late-alias-maps':
                (thread.parent / tid / 'fd/6').unlink()
            (worker / 'maps').write_text('')
            opened.close()
            remaining.unlink()
        elif name in ('late-fd-denied', 'late-fd-error-hit'):
            (worker / 'fd/6').unlink()
            number = errno.EACCES if name == 'late-fd-denied' else errno.EIO
            ok = fd_lookups == 2 and any(
                row['tid'] == '43' and row['field'] == 'fd/6' and row['errno'] == number for row in gaps)
            if name == 'late-fd-error-hit':
                (worker / 'fd/7').unlink()
                ok = ok and result.state == 'blocked' and any(
                    hit['kind'] == 'fd' and hit['tid'] == '43' for hit in result.hits)
            else:
                ok = ok and result.state == 'unknown'
        elif name in ('late-file-maps', 'late-anonymous'):
            (worker / 'maps').write_text('')
            if name == 'late-anonymous':
                (worker / 'fd/6').unlink()
                ok = worker.exists() and result.state == 'clear_observation' and not gaps
            else:
                ok = result.state == 'unknown' and any(
                    row['tid'] == '43' and row['field'] == 'maps' and row['errno'] is None for row in gaps)
        elif name in ('late-short-maps', 'late-malformed-hit', 'maps-cap'):
            (worker / 'maps').write_text('')
            reason = 'maps_truncated:42:43' if name == 'maps-cap' else 'maps_malformed:42:43'
            ok = any(row['tid'] == '43' and row['field'] == 'maps' and row['errno'] is None
                     and row['reason'] == reason for row in gaps)
            if name == 'late-malformed-hit':
                ok = ok and result.state == 'blocked' and any(
                    hit['kind'] == 'maps' and hit['tid'] == '43' for hit in result.hits)
            else:
                ok = ok and result.state == 'unknown'
        elif name == 'late-fd':
            ok = result.state == 'blocked' and any(
                hit['kind'] == 'fd' and hit['tid'] == '43' for hit in result.hits)
            (worker / 'fd/7').unlink()
        elif name == 'maps-error':
            ok = result.state == 'unknown' and any(
                row['pid'] == '42' and row['tid'] == '43' and row['comm'] == 'worker'
                and row['starttime'] == '123' and row['errno'] == errno.ELOOP
                and row['reason'] == 'maps_error:42:43' for row in gaps)
            (worker / 'maps').unlink()
            (worker / 'maps').touch()
        elif name in aliases:
            fd = (worker if name == 'alias-join' else thread) / 'fd/7'
            w.check(worker.exists() == (name == 'alias-join') and (fd / 'keep').samefile(src / 'keep'),
                    'N1_fd_reaches_src_' + name)
            fd.unlink()
            ok = result.state == 'unknown' and 'host_mount_alias' in result.reasons
        elif name in ('join', 'leave'):
            ok = result.state == 'clear_observation' and result.coverage['exited'] == int(name == 'leave')
        elif name in ('new-fd', 'old-maps', 'first-fd'):
            ok = result.state == 'blocked' and any(hit['kind'] == name.split('-')[1] for hit in result.hits)
        else:
            ok = result.state == 'unknown' and refusals[name] in result.reasons
            if name == 'unstable':
                ok = ok and any(row['pid'] == row['tid'] == '42' and row['comm'] == 'worker'
                                and row['starttime'] == '123' and row['errno'] is None
                                and row['reason'] == refusals[name] for row in gaps)
        if not ok:
            failures.append((name, result.state, result.reasons))
        else:
            w.check(ok, 'N1_' + name)
        if name == 'new-fd':
            (worker / 'fd/7').unlink()
        if name == 'old-maps':
            (thread / 'maps').write_text('')
        if name == 'view':
            (thread / 'root').unlink()
            (thread / 'root').symlink_to(tmpfs)
    if failures:
        raise AssertionError('N1_failures:' + repr(failures))


def b6(w: Witness) -> None:
    import ctypes
    if sys.platform != 'linux' or ctypes.CDLL(None).prctl(36, 1, 0, 0, 0):
        raise RuntimeError('B6 requires Linux subreaper for fixture teardown')
    _stalled_transport(w, darwin=False)
    w.counter.unlink()
    _stalled_transport(w, darwin=True)


def _stalled_transport(w: Witness, *, darwin: bool) -> None:
    import signal
    # Stall a transport grandchild under the real preserved command. The
    # witness adopts any leaks, even zombies, independently of batch ps.
    for name, body in {
        'git': r"""case "$1" in
  rev-parse) if [ "$2" = HEAD ]; then printf '%040d\n' 1; else echo task/TASK-1; fi ;;
  remote) echo https://github.com/example/fixture ;;
  ls-remote) sh -c 'if [ "$WITNESS_IGNORE_TERM" = yes ]; then trap "" TERM; fi
                   cat /proc/$$/stat > "$WITNESS_COUNT"; sleep 12 & wait' & wait ;;
  *) exit 91 ;;
esac""",
        'gh': """echo '[{"data":{"repository":{"pullRequests":{"totalCount":0,"nodes":[],"pageInfo":{"hasNextPage":false,"endCursor":null}}}}}]'""",
    }.items():
        fixture = w.fixtures / name
        fixture.write_text('#!/bin/sh\n' + body + '\n')
        fixture.chmod(0o700)
    argv = [sys.executable, str(w.scripts / 'worktree_safety.py'), '--timeout', '1',
            'preserved', str(w.primary), str(w.primary), 'TASK-1']
    if darwin:
        # Only the inner helper takes the Darwin branch. Its parent still
        # adopts orphans on Linux, standing in for launchd.
        argv[1:2] = ['-c', 'import sys; sys.path.insert(0, sys.argv.pop(1)); '
                     'import worktree_safety as s; sys.platform="darwin"; sys.exit(s.main())', str(w.scripts)]
    proc = subprocess.Popen(argv, env=dict(w.env, WITNESS_IGNORE_TERM='yes' if darwin else 'no'),
                            start_new_session=True, stdout=subprocess.PIPE, text=True)
    try:
        out, _ = proc.communicate(timeout=4)
        w.check(proc.returncode == 2 and json.loads(out)['reason'] == 'safety_deadline'
                and w.counter.exists(), 'B6_transport_timed_out')
        fields = w.counter.read_text().split()
        w.check(int(fields[4]) == proc.pid, 'B6_transport_in_owner_group')
        if darwin:
            # Only the adopter can wait for exited orphans. A live one
            # returns pid zero here and must fail before teardown.
            try:
                while True:
                    w.check(os.waitpid(-1, os.WNOHANG)[0] > 0, 'B6_darwin_no_live_orphan')
            except ChildProcessError:
                w.check(not Path('/proc', fields[0]).exists(), 'B6_darwin_transport_settled')
            return
        try:
            os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            w.check(not Path('/proc', fields[0]).exists(), 'B6_transport_reaped')
        else:
            raise AssertionError('B6_leaked_descendant')
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        while True:
            try:
                os.waitpid(-1, 0)
            except ChildProcessError:
                break


def j1(w: Witness) -> None:
    row = w.candidate('TASK-request')
    _, prep = w.prepare(w.inventory([row]), 'prepared')
    prep_path = w.root / 'prepared/preparation.json'
    def request(name: str, hint: str | None = None, budget: str = '300') -> dict[str, Any]:
        argv = [sys.executable, str(w.scripts / 'observe_cleanup_batch.py'), 'job-request', '--preparation', str(prep_path),
                '--output', str(w.root / (name + '.json')), '--evidence-dir', str(w.workspace / 'output/TASK-actor' / name),
                '--deadline-seconds', '60', '--candidate-timeout-seconds', '60', '--max-runtime-seconds', budget]
        if hint is not None:
            argv += ['--cwd-hint', hint]
        return w.run(argv)
    for name, hint in (('absolute', str(w.workspace)), ('traversal', '../'), ('embedded', 'repos/../repos')):
        receipt = request(name, hint)
        w.check(receipt['exit_code'] != 0 and not (w.root / (name + '.json')).exists() and not w.sink.exists(), 'invalid_request_zero_submit:' + name)
    w.check(request('budget', budget='120')['exit_code'] != 0, 'insufficient_budget_refused')
    for name, hint in (('omitted', None), ('relative', 'repos/fixture')):
        receipt = request(name, hint)
        w.check(receipt['exit_code'] == 0, 'supported_render:' + name)
        value = json.loads((w.root / (name + '.json')).read_text())
        code = "from runtime.daemon.routes.jobs import SubmitBody,_validate_cwd_hint; import json,sys; body=SubmitBody.model_validate(json.load(sys.stdin)); _validate_cwd_hint(body.cwd_hint); print('shipping validators accepted')"
        receipt = w.run(['uv', 'run', '--frozen', 'python', '-c', code], cwd=w.source,
                        stdin=json.dumps(value))
        w.check(receipt['exit_code'] == 0, 'actual_shipping_SubmitBody_cwd_validator:' + name)
    receipt = w.run(['happyranch', 'jobs', 'submit', '--org', 'fixture', '--from-file', str(w.root / 'omitted.json')])
    w.check(receipt['exit_code'] == 17 and len(w.sink.read_text().splitlines()) == 1, 'one_rejected_submit_no_retry')
    valid = json.loads((w.root / 'omitted.json').read_text())
    bound = {key: w.env[key] for key in ('WORKSPACE', 'PRIMARY', 'AGENT', 'ORG', 'ACTING_TASK', 'SESSION_ID', 'CLEANUP_MARKER')}
    for name, change in (('nonstring', {'cwd_hint': 1}), ('unknown', {'max_output_bytes': 1}),
                         ('interpreter', {'interpreter': 'python3'}), ('sid', {'session_id': 'wrong'}),
                         ('runner', {'runner': '/alternate'}), ('boolean', {'persistent': 1})):
        value = dict(valid, **change)
        code = "import sys,json; from pathlib import Path; sys.path.insert(0,sys.argv[1]); from observe_cleanup_batch import validate_job_request; data=json.load(sys.stdin); validate_job_request(data['request'],data['binding'],Path(data['workspace']))"
        receipt = w.run([sys.executable, '-c', code, str(w.scripts)], stdin=json.dumps({'request': value, 'binding': bound, 'workspace': str(w.workspace)}))
        w.check(receipt['exit_code'] != 0, 'closed_helper_request_negative:' + name)
    for hint in ('/absolute', '../', 'repos/../repos'):
        value = dict(valid, cwd_hint=hint)
        code = "from runtime.daemon.routes.jobs import SubmitBody,_validate_cwd_hint; import json,sys; body=SubmitBody.model_validate(json.load(sys.stdin)); _validate_cwd_hint(body.cwd_hint)"
        receipt = w.run(['uv', 'run', '--frozen', 'python', '-c', code], cwd=w.source, stdin=json.dumps(value))
        w.check(receipt['exit_code'] != 0, 'actual_shipping_cwd_validator_negative:' + hint)
    scratch = w.copy_scripts('cwd-validation-regression')
    w.mutate(scratch, 'observe_cleanup_batch.py', '    if hint is not None and (', '    if False and (')
    receipt = w.run([sys.executable, str(scratch / 'observe_cleanup_batch.py'), 'job-request', '--preparation', str(prep_path), '--output', str(w.root / 'red-cwd.json'), '--evidence-dir', str(w.workspace / 'output/TASK-actor/red-cwd'), '--deadline-seconds', '60', '--candidate-timeout-seconds', '60', '--max-runtime-seconds', '300', '--cwd-hint', '/absolute'])
    w.check(receipt['exit_code'] == 0 and (w.root / 'red-cwd.json').exists() and len(w.sink.read_text().splitlines()) == 1, 'cwd_validation_regression_detected_no_extra_submission')
    w.missing.append('No real server session authorization/callback behavior follows from isolated request fixtures.')


def p1(w: Witness) -> None:
    inventory_path = w.inventory([])
    for name, task, expected in (
        ('failed', {'status': 'failed', 'executor_exit_code': 1, 'output_dir': None}, 'failed_unpublished'),
        ('pending', {'status': 'in_progress', 'output_dir': None}, 'result_admitted_terminal_pending'),
        ('active-empty', {'status': 'in_progress', 'output_dir': None}, 'local_complete_unpublished'),
        ('empty', {'status': 'completed', 'executor_exit_code': 0, 'output_dir': 'output/TASK-actor'}, 'published_empty')):
        args = [sys.executable, str(w.scripts / 'observe_cleanup_batch.py'), 'report', '--inventory', str(inventory_path)]
        for key, value in (('sequence', {}), ('task-projection', task), ('result-projection', {'result_id': None if name == 'active-empty' else 1, 'payload': {'status': 'completed'}}),
                           ('audit-projection', {'completion_report': name == 'empty'})):
            args += ['--' + key, str(w.write(w.root / (key + '.json'), value))]
        args += ['--output-dir', str(w.root / name)]
        receipt = w.run(args)
        value = json.loads((w.root / name / 'publication.json').read_text())
        w.check(value['state'] == expected, 'authoritative_publication:' + name)
        w.check((receipt['exit_code'] == 0) == (name != 'failed'), 'publication_cli_exit:' + name)
    scratch = w.copy_scripts('prefer-local-regression')
    w.mutate(scratch, 'observe_cleanup_batch.py', "state = 'failed_unpublished' if not published else 'failed'", "state = 'published_empty'")
    args[1] = str(scratch / 'observe_cleanup_batch.py')
    task = w.write(w.root / 'task-projection.json', {'status': 'failed', 'executor_exit_code': 1, 'output_dir': None})
    args[-1] = str(w.root / 'red-local-success')
    receipt = w.run(args)
    w.check(json.loads((w.root / 'red-local-success/publication.json').read_text())['state'] == 'published_empty', 'prefer_local_success_regression_detected')
    inventory = json.loads(inventory_path.read_text())
    inventory['repositories_state'] = 'absent'
    # A genuinely empty configured-repository view is witnessed separately in
    # a new disposable directory, never inferred from a failed Git listing.
    no_repo_workspace = w.root / 'no-repo-workspace'; no_repo_workspace.mkdir()
    w.env.update(WORKSPACE=str(no_repo_workspace), PRIMARY='')
    inventory['binding'] = {key: w.env[key] for key in inventory['binding']}
    inspection = w.run([sys.executable, '-c', "import os,sys; assert os.listdir(sys.argv[1])==[]; assert not os.path.lexists(sys.argv[1]+'/repos'); print('repository directory positively absent under inspected parent')", str(no_repo_workspace)])
    inventory['repository_receipts'] = [inspection]
    w.write(inventory_path, inventory)
    w.write(w.root / 'task-projection.json', {'status': 'completed', 'executor_exit_code': 0, 'output_dir': 'output/TASK-actor'})
    args[1] = str(w.scripts / 'observe_cleanup_batch.py'); args[-1] = str(w.root / 'no-repo')
    receipt = w.run(args)
    value = json.loads((w.root / 'no-repo/publication.json').read_text())
    w.check(receipt['exit_code'] == 0 and value['state'] == 'published_empty' and not value['sequence'], 'native_empty_repository_receipt_no_host_baseline')
    inventory['repository_receipts'] = []; w.write(inventory_path, inventory); args[-1] = str(w.root / 'missing-native')
    receipt = w.run(args)
    w.check(receipt['exit_code'] != 0 and json.loads((w.root / 'missing-native/publication.json').read_text())['state'] == 'incomplete_unpublished', 'missing_native_provenance_not_empty_success')
    w.missing.append('Synthetic task/result/audit projections never prove original callback/runtime behavior; Product18963 original callback command/HTTP/exit/error remain missing.')


def report_case(w: Witness, inventory: Path, sequence: dict[str, Any] | Path, name: str,
                *, preparation: Path | None = None, scripts: Path | None = None,
                task: dict[str, Any] | None = None, result_id: int | None = 71) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    argv = [sys.executable, str((scripts or w.scripts) / 'observe_cleanup_batch.py'), 'report', '--inventory', str(inventory)]
    for key, value in (('sequence', sequence), ('task-projection', task or {'status': 'in_progress', 'output_dir': None}),
                       ('result-projection', {'result_id': result_id}), ('audit-projection', {'completion_report': False})):
        argv += ['--' + key, str(value if isinstance(value, Path) else w.write(w.root / (name + '-' + key + '.json'), value))]
    if preparation is not None:
        argv += ['--preparation', str(preparation)]
    output = w.root / name
    argv += ['--output-dir', str(output)]
    receipt = w.run(argv)
    return (receipt, json.loads((output / 'publication.json').read_text()),
            json.loads((output / 'completion-intent.json').read_text()))


def r1(w: Witness) -> None:
    # P1/R1: admitted result with incomplete inventory, baseline or postcheck.
    row = w.candidate('TASK-evidence')
    inventory_path = w.inventory([row])
    inventory = json.loads(inventory_path.read_text())
    native = inventory['repository_receipts'][0]
    complete = {'complete': True, 'batch_started': True, 'baseline': {'complete': True},
                'batch': native, 'postcheck': {'complete': True}}
    cases = [('missing-inventory', dict(inventory, repository_receipts=[]), {}),
             ('failed-baseline', inventory, {'complete': False, 'batch_started': False, 'baseline': {'complete': False}}),
             ('missing-postcheck', inventory, dict(complete, postcheck={})),
             ('failed-postcheck', inventory, dict(complete, complete=False, postcheck={'complete': False})),
             ('incomplete-inventory', dict(inventory, complete=False), complete)]
    for name, census, sequence in cases:
        w.write(inventory_path, census)
        receipt, value, intent = report_case(w, inventory_path, sequence, name)
        w.check(receipt['exit_code'] != 0 and value['state'] == 'incomplete_unpublished'
                and intent['status'] == 'blocked', 'R1_incomplete_evidence_blocks:' + name)
        w.check(value['local_result_id'] == 71 and value['result_admitted_terminal_pending'] is True,
                'R1_pending_fact_retained:' + name)
    w.write(inventory_path, inventory)
    receipt, value, intent = report_case(w, inventory_path, complete, 'complete-pending')
    w.check(receipt['exit_code'] == 0 and value['state'] == 'result_admitted_terminal_pending'
            and intent['status'] == 'completed', 'R1_complete_pending_keeper')
    receipt, value, intent = report_case(w, inventory_path, complete, 'failed-lifecycle',
                                        task={'status': 'failed', 'executor_exit_code': 1, 'output_dir': None})
    w.check(receipt['exit_code'] != 0 and value['state'] == 'failed_unpublished'
            and intent['status'] == 'blocked', 'R1_failed_lifecycle_keeper')
    w.missing.append('P1/R1 projections do not prove sent callback, terminal execution or canonical publication.')


def r2(w: Witness) -> None:
    # T3/P1/R2: native nonempty inventory, verified known exclusions, zero action.
    rows = []
    young = w.candidate('TASK-young', dt.datetime.now(dt.timezone.utc).isoformat()); rows.append(young)
    active = w.candidate('TASK-active'); active['listing']['status'] = 'in_progress'; rows.append(active)
    foreign = w.candidate('TASK-foreign'); foreign['listing']['assigned_agent'] = 'another'; rows.append(foreign)
    historical = w.candidate('TASK-historical'); rows.append(historical)
    history = json.loads(w.history.read_text()); history['excluded_paths'] = [historical['candidate']]; w.write(w.history, history)
    inventory = w.inventory(rows)
    receipt, prep = w.prepare(inventory, 'excluded-preparation')
    w.check(receipt['exit_code'] == 0 and prep['state'] == 'no_candidates_complete' and prep['manifest'] == [], 'R2_known_excluded_prepared')
    preparation = w.root / 'excluded-preparation/preparation.json'
    originals = {path: path.read_bytes() for path in
                 (inventory, preparation, Path(prep['manifest_path']), w.history)}
    request = w.root / 'excluded-request.json'
    receipt = w.run([sys.executable, str(w.scripts / 'observe_cleanup_batch.py'), 'job-request',
                     '--preparation', str(preparation), '--output', str(request),
                     '--evidence-dir', str(w.workspace / 'output/TASK-actor/no-action')])
    w.check(receipt['exit_code'] == 0 and json.loads(receipt['stdout'])['request_emitted'] is False
            and not request.exists(), 'R2_verified_exclusions_zero_request')
    receipt, value, intent = report_case(w, inventory, {}, 'excluded-report', preparation=preparation, result_id=None)
    w.check(receipt['exit_code'] == 0 and value['state'] == 'local_complete_unpublished'
            and value['no_action_complete'] is True and intent['status'] == 'completed', 'R2_verified_exclusions_complete')
    w.check(value['inventory']['candidates'] == rows and value['preparation']['rows'] == prep['rows']
            and value['sequence'] == {} and not w.sink.exists(), 'R2_original_receipts_zero_batch_request')
    for name, change in (('binding', {'binding': dict(prep['binding'], SESSION_ID='wrong')}),
                         ('state-only', {'rows': []}), ('errors', {'errors': ['unknown']}),
                         ('manifest', {'manifest': [{'unknown': True}]}), ('frozen', {'frozen_selection': ['unknown']}),
                         ('missing-owner', {'receipts': []}), ('time', {'observed_at': '2027-01-01T00:00:00Z'})):
        bad = w.write(w.root / (name + '-preparation.json'), dict(prep, **change))
        # The verified inventory snapshot resides beside the original receipt.
        bad = w.write(preparation, json.loads(bad.read_text()))
        receipt, value, intent = report_case(w, inventory, {}, 'bad-' + name, preparation=bad)
        w.check(receipt['exit_code'] != 0 and intent['status'] == 'blocked', 'R2_invalid_preparation_refused:' + name)
        w.write(preparation, prep)
    def keeper(name: str, scripts: Path | None = None) -> None:
        for path, original in originals.items():
            w.check(path.read_bytes() == original, 'R2_original_bytes_valid:' + name + ':' + path.name)
        snapshot = preparation.parent / 'inventory.json'
        for path, key in ((inventory, 'inventory_sha256'), (snapshot, 'inventory_snapshot_sha256'),
                          (Path(prep['manifest_path']), 'manifest_sha256'), (w.history, 'history_sha256')):
            w.check(hashlib.sha256(path.read_bytes()).hexdigest() == prep[key],
                    'R2_digest_valid:' + name + ':' + key)
        receipt, value, intent = report_case(w, inventory, {}, name, preparation=preparation, scripts=scripts)
        w.check(receipt['exit_code'] == 0 and value['no_action_complete'] is True
                and value['evidence_errors'] == [] and intent['status'] == 'completed',
                'R2_isolated_valid_keeper:' + name)

    changed_inventory = json.loads(originals[inventory])
    changed_inventory['candidates'][0]['listing']['status'] = 'failed'
    faults = (('inventory', inventory, changed_inventory),
              ('manifest', Path(prep['manifest_path']), [{'bad': True}]),
              ('history', w.history, originals[w.history] + b' \n'))
    for name, path, changed in faults:
        keeper('before-' + name)
        try:
            if isinstance(changed, bytes):
                path.write_bytes(changed)
            else:
                w.write(path, changed)
            receipt, value, intent = report_case(w, inventory, {}, 'changed-' + name, preparation=preparation)
            cause = 'preparation_artifact_changed'
            w.check(receipt['exit_code'] != 0 and intent['status'] == 'blocked'
                    and value['evidence_errors'] == [cause], 'R2_changed_' + name + '_refused')
        finally:
            path.write_bytes(originals[path])
        keeper('restored-' + name)

    # Preserve the substantive changed-exclusion negative as well as the byte
    # digest fault. The causal history mutant below changes only whitespace,
    # keeping semantic exclusions and every independent guard valid.
    keeper('before-history-content')
    try:
        w.write(w.history, dict(history, excluded_paths=[]))
        receipt, value, intent = report_case(w, inventory, {}, 'changed-history-content', preparation=preparation)
        w.check(receipt['exit_code'] != 0 and intent['status'] == 'blocked'
                and value['evidence_errors'] == ['preparation_artifact_changed'], 'R2_changed_history_content_refused')
    finally:
        w.history.write_bytes(originals[w.history])
    keeper('restored-history-content')

    # Independently remove ONLY each selected validation in a disposable copy.
    # Every other input is valid; the SAME named refusal assertion must now fail.
    for name, path, changed in faults[1:]:
        scratch = w.copy_scripts('R2-' + name + '-validation-control')
        before = (scratch / 'observe_cleanup_batch.py').read_bytes()
        if name == 'manifest':
            w.mutate(scratch, 'observe_cleanup_batch.py',
                     "            or read_json(manifest) != preparation['manifest']\n            or digest(manifest) != preparation['manifest_sha256']\n", '')
        else:
            w.mutate(scratch, 'observe_cleanup_batch.py',
                     "            or digest(history) != preparation['history_sha256']", '')
        try:
            keeper('control-before-' + name, scratch)
            if isinstance(changed, bytes):
                path.write_bytes(changed)
            else:
                w.write(path, changed)
            receipt, value, intent = report_case(w, inventory, {}, 'control-changed-' + name,
                                                preparation=preparation, scripts=scratch)
            named_assertion = ('R2_changed_' + name + '_refused')
            detected = (receipt['exit_code'] != 0 and intent['status'] == 'blocked'
                        and value['evidence_errors'] == ['preparation_artifact_changed'])
            w.write(w.root / ('R2-' + name + '-control-result.json'),
                    {'named_assertion': named_assertion, 'assertion_met': detected,
                     'receipt': receipt, 'publication': value, 'intent': intent,
                     'verification_level': 'shipping report subprocess over disposable single-validation mutant'})
            w.check(not detected and receipt['exit_code'] == 0 and value['no_action_complete'] is True,
                    'R2_named_assertion_fails_without_' + name + '_validation')
        finally:
            path.write_bytes(originals[path])
            (scratch / 'observe_cleanup_batch.py').write_bytes(before)
        keeper('control-restored-' + name, scratch)
    # Unknown/exhausted receipt never becomes known empty.
    unknown = w.candidate('TASK-unknown', 'naive-or-unknown')
    inventory = w.inventory([unknown]); receipt, prep = w.prepare(inventory, 'unknown-preparation')
    receipt, value, intent = report_case(w, inventory, {}, 'unknown-report', preparation=w.root / 'unknown-preparation/preparation.json')
    w.check(receipt['exit_code'] != 0 and intent['status'] == 'blocked', 'R2_unknown_exhausted_refused')
    inventory = w.inventory([])
    receipt, value, intent = report_case(w, inventory, {}, 'literal-empty')
    w.check(receipt['exit_code'] == 0 and value['native_empty_inventory'], 'R2_literal_empty_keeper')
    useful = w.candidate('TASK-useful'); inventory = w.inventory([useful])
    receipt, prep = w.prepare(inventory, 'useful-preparation')
    w.check(receipt['exit_code'] == 0 and prep['state'] == 'prepared_nonempty' and len(prep['manifest']) == 1, 'R2_useful_preparation_keeper')


def r3(w: Witness) -> None:
    # O3/R3 actual default native batch, postwrite and final-sequence faults.
    row = w.candidate('TASK-write-refusal', dt.datetime.now(dt.timezone.utc).isoformat())
    manifest = w.write(w.root / 'manifest.json', [{key: row[key] for key in ('candidate', 'containing', 'kind', 'allocated_bytes')}])
    invalid = w.write(w.root / 'invalid-manifest.json', [{'bad': 'schema'}])
    for name, path, fault in (('postwrite-refusal', manifest, 'deny'), ('postwrite-batch-failure', invalid, 'deny'),
                              ('after-file-failure', manifest, 'after.json'), ('sequence-file-failure', manifest, 'sequence.json')):
        output = w.root / name
        change = {'deny': str(output)} if fault == 'deny' else {'block_file': str(output / fault)}
        w.replies['findmnt'] = {'default': w.native_mount, '2': dict(w.native_mount, **change)}
        try:
            receipt, sequence = w.observed(path, name)
        finally:
            if output.exists(): output.chmod(0o700)
        before = json.loads((output / 'before.json').read_text())
        if before.get('complete') is not True:
            w.missing.append('O3/R3 supported host baseline unavailable: ' + json.dumps(before.get('errors'))); return
        w.check(receipt['exit_code'] != 0 and sequence.get('complete') is False
                and sequence.get('unknown_postcondition') is True and sequence.get('write_errors'), 'R3_postwrite_nonzero_unknown:' + name)
        batch = sequence['batch']
        w.check(isinstance(batch['argv'], list) and batch['argv'][1].endswith('/run_cleanup_batch.py')
                and batch['cwd'] == str(w.workspace) and isinstance(batch['stdout'], str)
                and isinstance(batch['stderr'], str) and type(batch['exit_code']) is int, 'R3_native_batch_receipt_retained:' + name)
        w.check(sequence['binding']['SESSION_ID'] == w.env['SESSION_ID']
                and sequence['source_sha256']['observe_cleanup_batch.py']
                and sequence['manifest_sha256'] and sequence['history_sha256'], 'R3_source_binding_retained:' + name)
        if path == manifest:
            journal = [json.loads(line) for line in (output / 'journal.jsonl').read_text().splitlines()]
            w.check(batch['exit_code'] == 0 and len(journal) == 1 and journal[0]['receipt']['reason'] == 'gate:retention-age', 'R3_actual_native_refusal:' + name)
        else:
            w.check(batch['exit_code'] != 0 and not sequence['postcheck']['complete'], 'R3_batch_and_postwrite_causes_retained')
        if fault in ('deny', 'sequence.json'):
            fallback = json.loads(receipt['stdout'])
            w.check(fallback['kind'] == 'cleanup_sequence_fallback' and fallback['persisted'] is False
                    and fallback['sequence'] == sequence, 'R3_explicit_captured_fallback:' + name)
        else:
            w.check((output / 'sequence.json').is_file(), 'R3_durable_sequence_keeper')
        w.check(json.loads((output / 'batch.json').read_text()) == batch, 'R3_batch_persisted_before_postwrite:' + name)
    # R3.1: actual observer -> writer -> shipping report. Late faults occur
    # AFTER full success bytes exist, in disposable source only. A useful valid
    # preparation is retained; the fresh task then becomes too young so the
    # default native batch refuses before scanner/removal.
    useful = w.candidate('TASK-late-write')
    inventory = w.inventory([useful])
    receipt, prep = w.prepare(inventory, 'late-preparation')
    w.check(receipt['exit_code'] == 0 and prep['state'] == 'prepared_nonempty', 'R3_late_useful_valid_preparation')
    w.records['TASK-late-write']['completed_at'] = dt.datetime.now(dt.timezone.utc).isoformat()
    manifest = Path(prep['manifest_path'])
    w.replies['findmnt'] = {'default': w.native_mount}
    receipt, clean = w.observed(manifest, 'late-clean')
    if clean.get('baseline', {}).get('complete') is not True:
        w.missing.append('R3.1 full-observer host baseline unavailable'); return
    w.check(receipt['exit_code'] == 0 and clean['complete'] is True, 'R3_late_clean_observer_keeper')
    result, value, intent = report_case(w, inventory, w.root / 'late-clean/sequence.json', 'late-clean-report')
    w.check(result['exit_code'] == 0 and intent['status'] == 'completed', 'R3_late_clean_report_keeper')
    for fault in ('flush', 'fsync', 'close', 'link'):
        scratch = w.copy_scripts('late-' + fault + '-source')
        writer = scratch / 'prepare_cleanup.py'
        original = writer.read_bytes()
        # Fault implementation deliberately lives only in the scratch copy.
        injection = r"""
# DISPOSABLE fault injection, never part of the shipping writer.
_original_open = Path.open
_original_fsync = os.fsync
_original_link = os.link
_fault = FAULT_LITERAL
class _LateFile:
    def __init__(self, handle): self.handle = handle
    def __enter__(self): self.handle.__enter__(); return self
    def __exit__(self, *args):
        answer = self.handle.__exit__(*args)
        if _fault == 'close': raise OSError('controlled late close failure after success bytes')
        return answer
    def __getattr__(self, name): return getattr(self.handle, name)
    def flush(self):
        self.handle.flush()
        if _fault == 'flush': raise OSError('controlled late flush failure after success bytes')
def _late_open(path, *args, **kwargs):
    handle = _original_open(path, *args, **kwargs)
    return _LateFile(handle) if path.name == '.sequence.json.pending' and args[:1] == ('x',) else handle
def _late_fsync(fd):
    if _fault == 'fsync' and Path(os.readlink('/proc/self/fd/' + str(fd))).name == '.sequence.json.pending':
        raise OSError('controlled late fsync failure after success bytes')
    return _original_fsync(fd)
def _late_link(source, destination, *args, **kwargs):
    if _fault == 'link' and Path(destination).name == 'sequence.json':
        raise OSError('controlled publication link failure after success bytes')
    return _original_link(source, destination, *args, **kwargs)
Path.open = _late_open
os.fsync = _late_fsync
os.link = _late_link
""".replace('FAULT_LITERAL', repr(fault))
        writer.write_text(original.decode() + injection)
        name = 'late-' + fault
        try:
            receipt, sequence = w.observed(manifest, name, scratch)
            output = w.root / name
            fallback = json.loads(receipt['stdout'])
            w.check(receipt['exit_code'] != 0 and sequence['complete'] is False
                    and sequence['unknown_postcondition'] is True and fallback['persisted'] is False,
                    'R3_late_observer_blocks:' + fault)
            pending = output / '.sequence.json.pending'
            w.check(json.loads(pending.read_text())['complete'] is True and not (output / 'sequence.json').exists(),
                    'R3_late_success_bytes_never_canonical:' + fault)
            w.check(sequence['write_errors'][-1]['artifact'] == 'sequence.json'
                    and ('controlled late ' + fault if fault != 'link' else 'controlled publication link')
                    in sequence['write_errors'][-1]['error'], 'R3_late_native_write_failure_retained:' + fault)
            batch = sequence['batch']
            w.check(batch == json.loads((output / 'batch.json').read_text())
                    and batch['argv'][1] == str(scratch / 'run_cleanup_batch.py')
                    and batch['cwd'] == str(w.workspace) and batch['exit_code'] == 0
                    and batch['error'] is None and isinstance(batch['stdout'], str) and isinstance(batch['stderr'], str),
                    'R3_late_native_batch_receipt_retained:' + fault)
            journal = [json.loads(line) for line in (output / 'journal.jsonl').read_text().splitlines()]
            w.check(len(journal) == 1 and journal[0]['receipt']['reason'] == 'gate:retention-age',
                    'R3_late_default_batch_refuses_before_scanner:' + fault)
            captured = output / 'captured-fallback.json'
            captured.write_text(receipt['stdout'])
            result, value, intent = report_case(w, inventory, captured, name + '-report')
            w.check(result['exit_code'] != 0 and value['state'] == 'incomplete_unpublished'
                    and intent['status'] == 'blocked' and value['sequence'] == sequence
                    and value['evidence_errors'] == ['observer_write_failure_fallback'],
                    'R3_late_shipping_report_blocks_with_native_evidence:' + fault)
            w.check(value['local_result_id'] == 71 and value['result_admitted_terminal_pending'] is True
                    and value['sequence']['binding'] == prep['binding']
                    and value['sequence']['source_sha256']['observe_cleanup_batch.py']
                    and value['sequence']['batch'] == batch and value['sequence']['write_errors'],
                    'R3_late_report_preserves_binding_source_pending_and_both_causes:' + fault)
            result, value, intent = report_case(w, inventory, pending, name + '-pending-report')
            w.check(result['exit_code'] != 0 and intent['status'] == 'blocked'
                    and value['evidence_errors'] == ['sequence_unavailable:sequence_staging_not_published'],
                    'R3_late_pending_bytes_refused_by_report:' + fault)
            result, value, intent = report_case(w, inventory, output / 'sequence.json', name + '-missing-report')
            w.check(result['exit_code'] != 0 and intent['status'] == 'blocked'
                    and value['result_admitted_terminal_pending'] is True
                    and value['evidence_errors'][0].startswith('sequence_unavailable:'),
                    'R3_late_missing_canonical_blocks_independently:' + fault)
        finally:
            writer.write_bytes(original)
        w.check(writer.read_bytes() == original, 'R3_late_scratch_source_restored:' + fault)
    # An earlier readable success record stays byte-preserved on exclusive
    # publication refusal. Authentic captured failure still controls reporting.
    output = w.root / 'existing-success'
    output.mkdir()
    canonical = w.write(output / 'sequence.json', clean)
    original = canonical.read_bytes()
    receipt, sequence = w.observed(manifest, 'existing-success')
    captured = output / 'captured-fallback.json'; captured.write_text(receipt['stdout'])
    result, value, intent = report_case(w, inventory, captured, 'existing-success-report')
    w.check(receipt['exit_code'] != 0 and canonical.read_bytes() == original
            and json.loads(original)['complete'] is True and sequence['complete'] is False
            and result['exit_code'] != 0 and intent['status'] == 'blocked'
            and value['sequence']['batch'] == sequence['batch'] and value['sequence']['write_errors'],
            'R3_captured_failure_overrides_preserved_success_record')

    # Exclusive publication refuses pre-existing evidence and partial attempts.
    script = "import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); from prepare_cleanup import write_json; write_json(Path(sys.argv[2]), {'complete':True})"
    for name, occupied in (('canonical', 'receipt.json'), ('pending', '.receipt.json.pending')):
        output = w.root / ('no-clobber-' + name); output.mkdir()
        existing = output / occupied; existing.write_bytes(b'original preserved bytes\n')
        result = w.run([sys.executable, '-c', script, str(w.scripts), str(output / 'receipt.json')])
        w.check(result['exit_code'] != 0 and existing.read_bytes() == b'original preserved bytes\n',
                'R3_writer_no_clobber_one_attempt:' + name)
    w.missing.append('O3/R3 refusal journals prove sequence only, never removals or scanner clearance.')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=CASES, required=True)
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--disposable-root', type=Path)
    parser.add_argument('--evidence-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    source = args.source_root.resolve(strict=True)
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    if any(args.evidence_dir.iterdir()):
        parser.error('evidence directory must be empty')
    if args.disposable_root:
        root = args.disposable_root
        if not root.is_absolute() or root.parent != Path('/tmp') or root.exists():
            parser.error('disposable root must be a new immediate /tmp child')
        root.mkdir(mode=0o700)
    else:
        root = Path(tempfile.mkdtemp(prefix='happyranch-cleanup-witness-', dir='/tmp'))
    value = root.lstat()
    if value.st_uid != os.getuid() or stat.S_IMODE(value.st_mode) != 0o700:
        parser.error('scratch ownership/mode mismatch')
    identity = (value.st_dev, value.st_ino)
    evidence: dict[str, Any] = {'case': args.case, 'scratch': str(root), 'identity': identity,
                               'python': sys.executable, 'version': sys.version, 'status': 'failed',
                               'four_answers': ['Observable named CLI/manifest/journal/publication assertions.',
                                                'Credible lexical/coercion/cap/admission/exit/publication regression or explicitly missing control.',
                                                'Existing scanner/batch tests cover different boundaries; retired units unused.',
                                                'Shipping subprocesses and external declarative commands; no production test seam.']}
    if args.case in ('B3', 'B4'):
        evidence['four_answers'] = [
            'B3 zombie/reaped: two acknowledged exit-2 refusals and batch exit0; B4 zombie leader with live thread/live/mixed/denied/malformed/empty ps: one acknowledged residue halt, exit3, row two absent.',
            'Bare killpg(0) rejects held zombies; skipping the group guard admits a second row with a live TERM-ignoring child or unknown membership.',
            'B1 covers early branch refusal and B2 missing namespaces; neither keeps an exited or live process in the runner group after receipt completion.',
            'No production seam. Test-side Popen birth keeps synthetic child ownership in the private witness session; actual shipping batch/runner/classifier/stop/publication execute, all children reaped. Linux-only state synchronization; Darwin execution NOT RUN.',
        ]
    elif args.case == 'R2':
        evidence['requirements'] = [
            {'finding': 'R2.1', 'scenario': 'Exact original inventory/preparation/manifest/history bytes, valid original/copy hashes and no-action keeper before/after each isolated fault',
             'input': 'Changed inventory listing, manifest content, history bytes and substantive exclusions',
             'expected': 'Only preparation_artifact_changed refusal, blocked intent/nonzero; exact restoration returns valid keeper',
             'level': 'shipping prepare/report CLI subprocesses in disposable Git repo'},
            {'finding': 'R2.1', 'scenario': 'Valid keeper in each single-validation disposable mutant',
             'input': 'Remove manifest content+digest checks OR only history digest check, with every independent input valid',
             'expected': 'Named refusal assertion false, mutant report exit0; restore artifact AND source and prove valid keeper',
             'level': 'focused causal report CLI controls; raw R2-*-control-result.json and command receipts'}]
        evidence['four_answers'] = [
            'Observable no-action/blocked intent, exact bytes/hashes, specific artifact refusal and before/after valid keeper at shipping report seam.',
            'Separate manifest and history digest mutants falsify named assertions with otherwise valid inputs; substantive history negative retained separately.',
            'Preparation/report digest coupling caused a masked control; existing inventory rejection and retired units cannot prove the selected validator.',
            'New disposable Git repo, exact original-byte restoration, shipping subprocesses and single-check scratch source copies; no production seam.']
    elif args.case == 'R3':
        evidence['requirements'] = [
            {'finding': 'R3.1', 'scenario': 'Useful valid preparation then fresh age refusal before scanner; clean observer/report keeper',
             'input': 'Scratch-only late flush/fsync/close/publication-link faults after complete success bytes are produced',
             'expected': 'Success bytes remain pending only; canonical absent; observer nonzero/unknown; shipping report blocks while retaining batch argv/cwd/exit/raw, failure/source/binding and pending result',
             'level': 'actual shipping host observer/default batch and report subprocesses, synthetic task/result projections; no callback'},
            {'finding': 'R3.1', 'scenario': 'Existing open/after-write/native-batch failure controls plus exclusive writer keepers',
             'input': 'Unreadable evidence directory, occupied canonical sequence path, after receipt path, invalid batch and occupied canonical/pending writer names',
             'expected': 'Original evidence retained, unknown/nonzero, both causes retained or captured; no clobber or retry',
             'level': 'actual observer/default native refusal batch plus exact writer subprocess'}]
        evidence['four_answers'] = [
            'Final shipping report after failed late persistence must produce blocked intent/nonzero with native receipt and admitted-result pending fact.',
            'Authenticated reviewer rejected-head fsync receipt supplies red proof; full repaired observer covers flush/fsync/close/link and clean/no-clobber keepers.',
            'Open-only faults missed complete bytes before fsync/close; existing native batch controls do not prove publication boundary; retired units unused.',
            'Actual default shipping batch refuses before scanner/removal in owned scratch; only scratch copies inject faults, report uses shipping source and captured raw fallback.']
    witness = None
    try:
        witness = Witness(source, root, args.evidence_dir)
        globals()[args.case.lower()](witness)
        evidence['status'] = 'executed_with_gaps' if witness.missing else 'executed'
    except (OSError, ValueError, AssertionError, subprocess.TimeoutExpired) as exc:
        evidence['error'] = str(exc)
    finally:
        if witness is not None:
            evidence.update(commands=witness.commands, assertions=witness.assertions, missing=witness.missing,
                            helper_sha256={path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                           for path in witness.scripts.iterdir() if path.is_file()})
        # Preserve source copies, setup inputs and raw observation/journal artifacts
        # in the evidence directory; remove only this fresh recorded root.
        shutil.copytree(root, args.evidence_dir / 'disposable-artifacts', symlinks=True)
        value = root.lstat()
        if (value.st_dev, value.st_ino) == identity and value.st_uid == os.getuid():
            shutil.rmtree(root)
            evidence['scratch_removed'] = True
        else:
            evidence['scratch_removed'] = False
        (args.evidence_dir / 'evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print(json.dumps({key: evidence[key] for key in ('case', 'status', 'scratch_removed')}))
    return 1 if evidence['status'] == 'failed' else 0


if __name__ == '__main__':
    raise SystemExit(main())
