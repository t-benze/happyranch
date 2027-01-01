"""Private worker-level cases for the schema shell's ordinary_return selector."""
from __future__ import annotations

import asyncio
import base64
import hashlib
from contextlib import asynccontextmanager, AsyncExitStack, closing, contextmanager, ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx

from runtime.daemon import runtimes
from runtime.daemon.__main__ import _initialize_runnable_startup, discover_completed_workflow_handoffs
from runtime.daemon.app import create_app, _wire_then_start_workers
from runtime.daemon.jobs_runner import attach_jobs_resume_main_loop
from runtime.daemon.lifetime_lock import acquire_daemon_lock, record_daemon_pid
from runtime.daemon.state import DaemonState
from runtime.infrastructure.db.tasks import Committed
from runtime.infrastructure.db.authority_v2_admission import authenticated_omitted_result
from runtime.orchestrator import run_step
from runtime.orchestrator.active_authority_policy import load_session_policy_binding
from runtime.orchestrator.executor_binary_registry import set_binary, validate_binary
from runtime.orchestrator.executors import ExecutorResult
from runtime.orchestrator.task_pause import discover_pause_work, eligible
from runtime.orchestrator.workflow_continuation import observation
from runtime.platform.macos_process_group import MacOSProcessGroupBackend
from runtime.runtime import RuntimeDir, port_file
from runtime.workflows import sequential_initiator
from runtime.workflows.recovery import classify_task
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget, prepare_layout_references
from runtime.workflows.sequential_settlement import sweep_sequential
from runtime.workflows.sequential_source_history import session_mode

MANAGER = 's3_manager'
WORKER = 's3_author'
API = '/api/v1/orgs/scratch/tasks'
OUTCOMES = dict(develop='produced', review='APPROVE', qa='PASS', finalize='merged')


LOST_CHAIN = ('recovered-cas', 'recovered-clear')
VALIDATION_LOSERS = ('invalid', 'exhaust', 'attachment', 'receipt', 'join', 'lost-settlement', 'failed-drain')
RECOVERED_THEN = ('recovered-then', 'recovered-final', 'recovered-rollback', 'recovered-mismatch', *LOST_CHAIN)
RECOVERED_FANOUT = ('recovered-first', 'recovered-last')
RECOVERED_JOINS = (*RECOVERED_THEN, *RECOVERED_FANOUT)
PRECLAIM = ('preclaim-provider', 'preclaim-busy', 'preclaim-selection', 'preclaim-legacy')
PRECLAIM_RACES = ('preclaim-callback', 'preclaim-unknown', 'preclaim-held')
PAUSED_REFUSALS = ('paused-child', 'paused-capacity', 'paused-double')
RIVAL = 'rival-child'
HISTORICAL = 'saturated-child'
HELD_EVENTS = ('unread-held', 'control-held')
LOST_EVENTS = (*HELD_EVENTS, 'unread-barrier')
LATE_EVENT = 'late-unread'
JOIN_EVENT = 'unread-join-prepared'
PAID_BOOT = ('join-pending', 'join-taken')
JOIN_BOOT = (*PAID_BOOT, 'join-double', 'join-rival')
LIVE_RELEASE = ('join-sweep', 'join-resume', 'join-debt', 'join-rehold')
JOIN_RELEASE = (*PAID_BOOT, *LIVE_RELEASE)
UNTAGGED_REFUSALS = (*LOST_EVENTS, JOIN_EVENT, 'control-cancel', 'unread-capacity', 'unread-prepared', 'control-capacity', 'control-prepared',
                     'unread-mixed', 'control-mixed', 'unread-paused', 'control-paused')
ATTRIBUTE_CASES = ('attribute-edit', 'empty-edit')
ALLOCATIONS = ('initial', 'links', 'combined')
BLOCKED_MEMBERS = ('blocked-member', 'retry-blocked')
NO_POST = ('manager-first-rc', 'manager-next-rc')
LEGACY_FAILURES = ('legacy-escalate', 'legacy-supersede', 'legacy-explicit', 'legacy-joint')
MANAGER_FAILURES = ('manager-escalate', 'manager-supersede', *NO_POST, *LEGACY_FAILURES)
SOLE_RESULTS = {'sole-match': 'APPROVE', 'sole-mismatch': 'REQUEST_CHANGES', 'sole-missing': None}
SOLE_STOPS = ('sole-stop', 'sole-empty', 'sole-refused', 'sole-prior-stop', 'sole-prior-carrier')
SOLE = (*SOLE_STOPS, *SOLE_RESULTS)
HISTORY = ('direct-archive-history', 'prior-stop', 'prior-refused', 'prior-carrier-later',
           'prior-retry', 'retry-stop', 'sole-prior-stop', 'sole-prior-carrier', 'plain-prior-stop')
PRIOR_WORKERS = ('cancel-first', 'cancel-last', 'prefix', 'failed', 'mixed')
PRIOR_NO_FEEDBACK = ('manager-first', 'subscribe-first', 'release-first', 'absent', 'aliases-current')
# Each changed history reaches both the sole stop and matching worker.
PRIOR_WAITS = {'wait': 1, 'wait-again': 2, 'wait-delayed': 2}
PRIOR_SAVED = ('retry-saved', 'retry-proposal')
PRIOR_EXTERNAL = ('retry-external', *PRIOR_SAVED)
PRIOR_REPEAT = ('retry-repeat', 'retry-repeat-missing', 'retry-repeat-carrier')
PRIOR_LOOKUPS = ('retry-next', 'retry-missing', 'retry-carrier', *PRIOR_REPEAT)
PRIOR_MIDDLE = ('middle-child', 'middle-wait')
PRIOR_DOUBLE = ('two-clears', *PRIOR_MIDDLE)
PRIOR_CHANGED = ('retry-self', *PRIOR_EXTERNAL, *PRIOR_LOOKUPS, *PRIOR_WAITS, 'aliases', *PRIOR_DOUBLE)
PRIOR_CLEARS = ('late-feedback', *PRIOR_DOUBLE)
PRIOR_ALIASES = ('aliases', 'aliases-between', 'aliases-old', 'aliases-current')
# The same latest system result can survive either a silent retry or cancellation.
PRIOR_FEEDBACK = {
    'feedback-first': 'direct-terminal:sole-empty',
    'feedback-subscribe': 'direct-terminal:direct-archive',
    'feedback-release': 'plain:plain-prior-stop',
    'cancel-feedback-first': 'plain:plain-prior-stop',
    'cancel-feedback-last': 'direct-terminal:sole-stop',
    'marked-feedback': 'direct-terminal:sole-stop',
    'late-feedback': 'direct-terminal:sole-empty',
    **dict.fromkeys((*PRIOR_CHANGED, 'retry-earlier', 'retry-fanout',
                     'aliases-old', 'aliases-between'), 'direct-terminal:sole-stop'),
}
PRIOR_DISPLAY = (*PRIOR_NO_FEEDBACK, *PRIOR_FEEDBACK)
PRIOR_OVERLAP = ('subscribe-first', 'release-first', 'feedback-subscribe', 'feedback-release')
PRIOR_CANCEL = ('cancel-feedback-first', 'cancel-feedback-last', 'marked-feedback')
RETIRED = ('direct-refused', 'direct-refused-later', 'carrier-refused', 'carrier-refused-later',
           'sole-refused', 'direct-twice', 'direct-third')
DRIFT = ('limit', 'mixed', 'renamed', 'boolean', 'numeric', 'before-validation', 'after-validation',
         'before-archive', 'restored-first', 'after-clear', 'restore-before-clear', 'restore-after-clear',
         'frozen-use', 'before-proposal', 'after-capture')
DIRECT_STOPS = ('direct-stop', 'direct-stop-later', 'retry-stop', *SOLE_STOPS,
                *(v for v in RETIRED if v.startswith('direct-')))
DIRECT_ARCHIVE = ('direct-archive', 'direct-archive-later', 'direct-archive-history', 'prior-stop',
                  'prior-refused', 'prior-carrier-later', 'prior-retry',
                  *(f'direct-{v}{suffix}' for v in DRIFT for suffix in ('', '-later')))
CARRIER_STOPS = ('carrier-stop', 'carrier-stop-later', *(v for v in RETIRED if v.startswith('carrier-')))
CARRIER_ARCHIVE = ('carrier-archive', 'carrier-archive-later',
                   *(f'carrier-{v}{suffix}' for v in DRIFT for suffix in ('', '-later')))
ADMISSION_FAILURES = ('carrier-validation', 'carrier-rollback')
DIRECT_TERMINALS = (*DIRECT_STOPS, *DIRECT_ARCHIVE, *SOLE_RESULTS)
CARRIER_FAILURES = (*CARRIER_STOPS, *CARRIER_ARCHIVE, *ADMISSION_FAILURES)
TERMINAL_CASES = (*DIRECT_TERMINALS, *CARRIER_FAILURES, *MANAGER_FAILURES)
CARRIER_RANGES = ('expect-only', 'pipeline-sparse')
PIPELINES = (*CARRIER_RANGES, 'pipeline', 'pipeline-mismatch', 'pipeline-failed', 'pipeline-close')
INNER_MEMBERS = ('manager-child', *PIPELINES, *CARRIER_FAILURES, *MANAGER_FAILURES)
STOPPED_MEMBERS = ('cancelled', 'superseded')
LOST_RETIREMENT = ('ordinary-lost-disposition', 'early-failed-retirement')
LOST_CALLBACK = ('missing-sweep', 'missing-put', 'missing-match')
FAILED_TAKES = ('fast-failed-put', 'fast-failed-match')
COMPENSATED = ('paid-compensated-put', 'paid-compensated-match')
PAID_WRITERS = ('paid-writer-put', 'paid-writer-match', *COMPENSATED)
PAID_CONTROLS = tuple(f'{control}-{order}-{action}' for control in ('pause', 'cancel')
                      for order in ('before', 'after') for action in ('put', 'match'))
BOOT_ERRORS = ('ordinary-wiring-error', 'ordinary-wiring-earlier')
BOOT_CALLBACKS = tuple(f'ordinary-{owner}-{stage}' for owner in ('wiring', 'validation')
                       for stage in ('start', 'deliver', 'missing')) + BOOT_ERRORS
BOOT_ORDERS = ('ordinary-pair-wiring', 'ordinary-pair-validation', 'ordinary-pair-late')
PAIRED_BOOT = (*BOOT_ORDERS, 'ordinary-wiring-earlier')
EARLY_TAKES = ('early-close', 'early-release', 'ordinary-close', 'ordinary-release',
               'ordinary-retired', 'early-retired', 'early-tick', 'ordinary-last-slot',
               'ordinary-live', 'early-live', *LOST_RETIREMENT)
CLOSING_PAIR = ('ordinary-first', 'ordinary-last', 'ordinary-reverse-first', 'ordinary-reverse-last',
                'ordinary-source-first', 'ordinary-source-last')
# Explicit expected tuples are independent of the handoff resolver.
RETRY_SELECTIONS = {
    'inherit': ({}, ('gpt-5-saved', 'low', 'founder')),
    'clear-model': ({'model': None}, (None, 'low', 'manager')),
    'clear-effort': ({'reasoning_effort': None}, ('gpt-5-saved', None, 'manager')),
    'clear-both': ({'model': None, 'reasoning_effort': None}, (None, None, None)),
    'edit-model': ({'model': 'gpt-5-new'}, ('gpt-5-new', 'low', 'manager')),
    'edit-effort': ({'reasoning_effort': 'medium'}, ('gpt-5-saved', 'medium', 'manager')),
    'repeat-model': ({'model': 'gpt-5-saved'}, ('gpt-5-saved', 'low', 'manager')),
}
TERMINAL_RETURNS = (RIVAL, 'nested', 'recovered-child', 'refused-child', *ATTRIBUTE_CASES, *PAUSED_REFUSALS, *PRECLAIM)
RECOVERY_CASES = ('resume', 'pause', 'landed', 'unlaunched')
FAILED_CHILDREN = (RIVAL, HISTORICAL, *PRECLAIM, 'preclaim-held', *PAUSED_REFUSALS, 'refused-child', 'blocked-child', 'executor-child', 'retry-child', 'capped-child')
ESCALATION = dict(trigger='The child reported a scope conflict.', blocked_work='The next change is on hold.',
                  authority_gap='The current brief excludes the change.',
                  decision_requested='May the manager extend the scope?',
                  recommendation='Keep the current boundary.')
QUESTION = 'The child reported a scope conflict.\nThe next change is on hold.\nThe current brief excludes the change.'
ANSWER = 'May the manager extend the scope?\nKeep the current boundary.'


def run_cases(shell: dict, *, usage: bool = False, volume: bool = False, opportunity: str = '') -> None:
    if '_return_phase' in shell:
        if shell['_return_phase'][0] == 'serial':
            _serial_capacity(shell)
            return
        asyncio.run(_arm(shell, *shell['_return_phase']))
        return

    # No inherited event loop, trackers, open DB, lifetime lock or cursor on boot.
    # Feed the identical shell source and layout selector to each interpreter.
    child = """
import sys
from scripts.org_fence_test_support import guardian_test_scope
_return_phase = tuple(sys.argv[1:3])
del sys.argv[1:3]
with guardian_test_scope():
    exec(compile(sys.stdin.read(), '<stdin>', 'exec'))
"""
    flags = ['--pr2-classic'] if shell['pr2_classic'] else []
    failures = []
    groups = [(name, 'reopen:none:done:legacy-resume') if name == 'resume' else (name,)
              for name in (*RECOVERY_CASES, 'linked')] if usage else [('ordinary', 'reopen')]
    if opportunity:
        groups = []
        if opportunity == 'ordinary_validation':
            for variant in BOOT_ORDERS:
                groups.append(tuple(f'{name}:join-pending:done:recovered-final:{variant}'
                                    for name in ('intact', 'boot', 'reopen')))
            for variant in ('withdraw', 'missing'):
                groups.append(tuple(f'{name}:drop:done:attachment:{variant}' for name in ('lose', 'dynamic')))
            for variant in BOOT_CALLBACKS:
                case = 'recovered-last' if 'wiring' in variant and variant not in PAIRED_BOOT else 'recovered-final'
                groups.append(tuple(f'{name}:join-pending:done:{case}:{variant}' for name in ('intact', 'boot')))
            groups.extend((f'intact:none:done:{case}',) for case in ('absent-names', 'broken-lookup'))
            for order, loss in (('early', 'drop'), ('late', 'fault'), ('invalid', 'drop'), ('exhaust', 'fault')):
                phases = ['lose', 'boot']
                if order in ('early', 'late'):
                    phases.append('reopen')
                groups.append(tuple(f'{name}:{loss}:escalate:{order}' for name in phases))
        elif opportunity == 'ordinary_failures':
            groups.append(('job-loss:none:done:direct-terminal:sole-stop+wait-again',))
            for case in ('recovered-last', 'recovered-final'):
                groups.append(tuple(f'{name}:join-capacity:done:{case}:inherit' for name in ('intact', 'reopen')))
            groups.append(tuple(f'{name}:join-original:done:recovered-last:retry-blocked'
                                for name in ('intact', 'reopen')))
            for variant in CLOSING_PAIR:
                case = 'recovered-first' if 'reverse' in variant else 'recovered-last'
                groups.append(tuple(f'{name}:none:done:{case}:{variant}' for name in ('intact', 'reopen')))
            groups.append(tuple(f'{name}:none:done:plain:plain-prior-stop' for name in ('intact', 'reopen')))
            # Keep the same initial wait and final assignment. Change only
            # the fanout whose actual winning join precedes the assignment.
            for prior in PRIOR_WORKERS:
                for case, variant in (('direct-terminal', 'sole-stop'), ('plain', 'plain-prior-stop')):
                    groups.append(tuple(f'{name}:none:done:{case}:{variant}+{prior}' for name in ('intact', 'reopen')))
            for prior, target in PRIOR_FEEDBACK.items():
                groups.append(tuple(f'{name}:none:done:{target}+{prior}' for name in ('intact', 'reopen')))
                if prior in PRIOR_CHANGED:
                    groups.append(tuple(f'{name}:none:done:plain:plain-prior-stop+{prior}'
                                        for name in ('intact', 'reopen')))
                    for stage in ('select', 'prepare', 'claim'):
                        groups.append(tuple(f'{name}:none:done:{target}+{prior}@pair-{stage}'
                                            for name in ('intact', 'reopen')))
                        groups.append((f'intact:none:done:plain:plain-prior-stop+{prior}@tagged-pair-{stage}',))
                elif prior in ('retry-earlier', 'retry-fanout', 'aliases-between'):
                    groups.append(tuple(f'{name}:none:done:{target}+{prior}@pair-select'
                                        for name in ('intact', 'reopen')))
            groups.append(('intact:none:done:plain:plain-prior-stop+two-clears@tagged-put-conflict',))
            # A lost original cannot be reused as its restored control.
            for prior, gates in (
                ('cancel-feedback-first', ('tagged-pair-select', 'tagged-pair-prepare', 'tagged-pair-claim',
                                           'tagged-put-conflict')),
                ('feedback-first', ('pair-select', 'pair-prepare', 'pair-claim', 'late-prepare', 'late-debit')),
                ('late-feedback', ('late-claim', 'late-failure')),
                ('two-clears', ('late-prepare', 'late-claim', 'late-debit', 'late-failure')),
                ('middle-child', ('late-prepare', 'late-claim')),
                ('middle-wait', ('late-prepare', 'late-claim')),
                ('retry-repeat', ('late-prepare',)),
            ):
                for gate in gates:
                    loss = 'join-unknown' if gate in ('late-debit', 'late-failure') else 'none'
                    phases = ('intact',) if gate.startswith('tagged-') else ('intact', 'reopen')
                    groups.append(tuple(f'{name}:{loss}:done:{PRIOR_FEEDBACK[prior]}+{prior}@{gate}'
                                        for name in phases))
            for prior in PRIOR_NO_FEEDBACK:
                if prior == 'aliases-current':
                    groups.append(tuple(f'{name}:none:done:direct-terminal:sole-stop+{prior}'
                                        for name in ('intact', 'reopen')))
                    continue
                for variant in ('sole-empty', 'direct-archive'):
                    groups.append(tuple(f'{name}:none:done:direct-terminal:{variant}+{prior}'
                                        for name in ('intact', 'reopen')))
            groups.append(tuple(f'{name}:none:done:direct-terminal:sole-refused+prefix' for name in ('intact', 'reopen')))
            for gate in ('run-step', 'select', 'recheck', 'prepare', 'claim', 'thread', 'peer', 'debit', 'failure',
                         'live-retry', 'late-prepare', 'late-claim', 'late-stop', 'late-debit', 'late-failure',
                         'tagged-select', 'tagged-put-other', 'tagged-put-conflict', 'tagged-prepare', 'tagged-stale'):
                loss = {'debit': 'join-original', 'failure': 'join-prepared',
                        'late-debit': 'join-unknown', 'late-failure': 'join-unknown'}.get(gate, 'none')
                target = 'plain:plain-prior-stop' if gate.startswith('tagged-') else 'direct-terminal:sole-refused'
                # A veto before put or preparation leaves a successful plain
                # child outstanding. Only a new, healthy boot can use the
                # existing repair right in these two loss controls.
                phases = (('intact', 'boot', 'reopen') if gate in ('tagged-put-conflict', 'tagged-stale')
                          else ('intact', 'reopen'))
                groups.append(tuple(f'{name}:{loss}:done:{target}@{gate}' for name in phases))
            groups.append(('intact:join-readback:done:direct-terminal:direct-refused',))
            for variant in TERMINAL_CASES:
                orders = (('joint',) if variant == 'legacy-joint' else RECOVERED_FANOUT if variant in MANAGER_FAILURES else
                          ('direct-terminal',) if variant in DIRECT_TERMINALS else ('recovered-first',))
                for order in orders:
                    losses = ('none', 'join-original', 'join-prepared', 'join-unknown')
                    if variant == 'sole-match':
                        losses = ('none', 'join-sweep', 'join-resume', 'join-prepared', 'join-unknown')
                    for loss in losses:
                        groups.append(tuple(f'{name}:{loss}:done:{order}:{variant}' for name in ('intact', 'reopen')))
            for variant in ('manager-child', *PIPELINES, *STOPPED_MEMBERS):
                groups.append(tuple(f'{name}:none:done:recovered-first:{variant}' for name in ('intact', 'reopen')))
            for case in ('recovered-first', 'recovered-last', 'recovered-then'):
                for variant in BLOCKED_MEMBERS:
                    groups.append(tuple(f'{name}:none:done:{case}:{variant}' for name in ('intact', 'reopen')))
            for case in ('recovered-final', 'recovered-last'):
                for variant in EARLY_TAKES:
                    phases = ('intact',) if variant in LOST_RETIREMENT else ('intact', 'reopen')
                    groups.append(tuple(f'{name}:none:done:{case}:{variant}' for name in phases))
                for variant in (*ALLOCATIONS, *RETRY_SELECTIONS, 'absent-binding', 'sparse-binding'):
                    groups.append(tuple(f'{name}:none:done:{case}:{variant}' for name in ('intact', 'reopen')))
                for variant in ('combined', 'inherit', 'paid-put', 'paid-match'):
                    groups.append(tuple(f'{name}:join-resume:done:{case}:{variant}' for name in ('intact', 'reopen')))
                for variant in ('entered-put', 'entered-match'):
                    groups.append(tuple(f'{name}:join-resume:done:{case}:{variant}' for name in ('intact', 'reopen')))
                for variant in LOST_CALLBACK:
                    groups.append((f'intact:join-resume:done:{case}:{variant}',))
            for cut in ('admit', 'claim', 'refusal', 'replaced', 'winner', 'publish', 'displaced', 'returned', 'decision'):
                groups.append(tuple(f'{name}:none:escalate:cut-{cut}' for name in ('intact', 'reopen')))
            groups.append(('periodic:drop:done:legacy', 'reopen:drop:done:legacy'))
            for case in TERMINAL_RETURNS:
                ending = 'done' if case in ('nested', *ATTRIBUTE_CASES) else 'escalate'
                for phases, loss in ((('intact',), 'none'), (('periodic',), 'drop'), (('lose', 'boot'), 'drop')):
                    groups.append(tuple(f'{name}:{loss}:{ending}:{case}' for name in (*phases, 'reopen')))
            for case in ('manager-capacity', 'manager-prepared', *RECOVERED_JOINS, *UNTAGGED_REFUSALS):
                phases = ('intact',) if case == 'unread-barrier' else ('intact', 'reopen')
                if case in HELD_EVENTS:
                    phases = ('intact', 'boot', 'reopen')
                groups.append(tuple(f'{phase}:none:done:{case}' for phase in phases))
            groups.append((f'mail:original:escalate:{LATE_EVENT}', f'reopen:original:escalate:{LATE_EVENT}'))
            for case in ('preclaim-callback', 'preclaim-unknown'):
                groups.append((f'intact:none:done:{case}', f'reopen:none:done:{case}'))
            groups.append(('periodic:busy:escalate:preclaim-held', 'reopen:busy:escalate:preclaim-held'))
            for case in ('recovered-then', 'recovered-last'):
                groups.append(tuple(f'{name}:busy:done:{case}' for name in ('lose', 'boot', 'reopen')))
                groups.append((f'intact:unpaid:done:{case}',))
                groups.append((f'intact:prior-unpaid:done:{case}',))
                for refusal in (*LIVE_RELEASE, 'join-prepared', 'join-mixed', 'join-capacity',
                                'join-paused', 'join-denied-paused', 'join-readback'):
                    if refusal == 'join-readback':
                        groups.append((f'intact:{refusal}:done:{case}',))
                        continue
                    groups.append(tuple(f'{name}:{refusal}:done:{case}' for name in ('intact', 'reopen')))
                for order in ('early', 'late', 'ready-first', 'race', 'jobs', *VALIDATION_LOSERS):
                    phases = ('lose', 'boot') if order in VALIDATION_LOSERS else ('lose', 'boot', 'reopen')
                    groups.append(tuple(f'{name}:validate-{order}:done:{case}' for name in phases))
                groups.append(tuple(f'{phase}:join-unknown:done:{case}' for phase in ('intact', 'reopen')))
            # A retired debit still needs a delivery before the idle reopen.
            # An earlier leg must lose even when the paid item has left the queue.
            for case in ('recovered-then', 'recovered-final', 'recovered-last'):
                for collision in (PAID_BOOT if case == 'recovered-then' else JOIN_BOOT):
                    phases = ('intact', 'boot', 'reopen')
                    groups.append(tuple(f'{phase}:{collision}:done:{case}' for phase in phases))
            for verdict in ('match', 'mismatch'):
                groups.append(tuple(f'{phase}:last-{verdict}:done:recovered-then' for phase in ('intact', 'reopen')))
            for case, tick in (('recovered-then', 'before'), ('recovered-then', 'put'),
                               ('recovered-mismatch', 'put'), ('recovered-final', 'put'),
                               ('recovered-last', 'put'),
                               ('recovered-last', 'parent')):
                groups.append(tuple(f'{name}:tick-{tick}:done:{case}' for name in ('intact', 'reopen')))
            for failure in ('blocked-child', 'executor-child'):
                for phases, loss in ((('intact',), 'none'), (('periodic',), 'drop'), (('lose', 'boot'), 'fault')):
                    groups.append(tuple(f'{name}:{loss}:escalate:{failure}' for name in (*phases, 'reopen')))
            for failure in ('retry-child', 'capped-child', 'lineage-child', 'spent', 'later',
                            'manager-tail', 'child-tail'):
                groups.append(tuple(f'{name}:drop:escalate:{failure}' for name in ('periodic', 'reopen')))
        elif opportunity == 'ordinary_scale':
            for n in (0, 4, 12, 61):
                for route in ('ordinary', 'intact', 'periodic', 'lose'):
                    for loss in (('none',) if route in ('ordinary', 'intact') else ('drop', 'fault')):
                        end = 'done' if route == 'ordinary' else 'escalate'
                        phases = (route, 'boot') if route == 'lose' else (route,)
                        # Isolate wall-clock samples from SQL and lock observers.
                        for sample in ('scale', 'time'):
                            groups.append(tuple(f'{name}:{loss}:{end}:{sample}-{n}' for name in (*phases, 'reopen')))
        elif opportunity == 'ordinary_mail':
            for origin in ('original', 'repair'):
                groups.append(tuple(f'{name}:{origin}:escalate:mail' for name in ('mail', 'reopen')))
        elif opportunity == 'ordinary_contention':
            for case in ('recovered-final', 'recovered-last'):
                for variant in ('paid-race-put', 'paid-race-match', *PAID_WRITERS, *PAID_CONTROLS, 'paid-reuse'):
                    groups.append(tuple(f'{name}:join-resume:done:{case}:{variant}' for name in ('intact', 'reopen')))
                for variant in ('fast-lost-put', 'fast-lost-match', 'fast-write-put', 'fast-write-match', *FAILED_TAKES):
                    phases = ('intact',) if variant in FAILED_TAKES else ('intact', 'reopen')
                    groups.append(tuple(f'{name}:join-resume:done:{case}:{variant}' for name in phases))
                groups.append(tuple(f'{name}:join-taken:done:{case}:paid-replacement'
                                    for name in ('intact', 'boot', 'reopen')))
            for cut in ('ordered8', 'eligibility', 'prepared', 'writer', 'busy', 'drift'):
                route, loss = ('periodic', cut) if cut in ('busy', 'drift') else ('intact', 'none')
                groups.append(tuple(f'{name}:{loss}:escalate:{cut}' for name in (route, 'reopen')))
        elif opportunity == 'ordinary_collisions':
            for route in ('native', 'dirty', 'malformed'):
                for outcome in ('stop', 'rollback', 'miss', 'reverse'):
                    groups.append(tuple(f'{name}:none:done:peer-{route}-{outcome}' for name in ('intact', 'reopen')))
            for origin in ('original', 'repair'):
                for scenario in ('pending', 'prepared', 'live', 'late', 'next-taken', 'next-pending', 'resume'):
                    for end in ('done', 'escalate'):
                        groups.append(tuple(f'{name}:{origin}:{end}:{scenario}' for name in ('collision', 'reopen')))
        else:
            assert opportunity == 'ordinary_pages'
            for publisher in ('source', 'control'):
                for loss in ('drop', 'fault'):
                    groups.append(tuple(f'{name}:{loss}:escalate:{publisher}' for name in ('periodic', 'reopen')))
            for loss in ('drop', 'fault'):
                groups.append(tuple(f'{name}:{loss}:escalate:tail' for name in ('lose', 'boot', 'reopen')))
    elif volume:
        groups = [('volume:none:done', 'reopen:none:done'), ('volume:drop:done', 'reopen:drop:done')]
        groups.append(tuple(f'{name}:drop:done:physical' for name in ('lose', 'boot', 'reopen')))
        for loss, size in (('none', 'growth'), ('none', 'large'), ('drop', 'combined')):
            groups.append((f'volume:{loss}:done:{size}', f'reopen:{loss}:done:{size}'))
        for size in ('dense-7417', 'dense-8593'):
            for route, loss, outcome in (('periodic', 'drop', 'select'), ('intact', 'none', 'stop'),
                                         ('intact', 'none', 'miss')):
                groups.append(tuple(f'{name}:{loss}:done:{size}-{outcome}' for name in (route, 'reopen')))
            for route, loss in (('intact', 'none'), ('periodic', 'drop'), ('lose', 'drop')):
                phases = [route, 'boot'] if route == 'lose' else [route]
                groups.append(tuple(f'{name}:{loss}:done:{size}' for name in [*phases, 'reopen']))
    elif not usage:
        for route in ('intact', 'periodic', 'lose'):
            for loss in (('none',) if route == 'intact' else ('drop', 'fault')):
                for end in ('done', 'escalate'):
                    phases = [route, 'boot'] if route == 'lose' else [route]
                    groups.append(tuple(f'{name}:{loss}:{end}' for name in [*phases, 'reopen']))
        groups.append(('serial',))
    for phases in groups:
        with tempfile.TemporaryDirectory(prefix='ordinary-return-') as scratch:
            assert Path(scratch).stat().st_mode & 0o777 == 0o700
            for phase in phases:
                print('BEGIN ordinary return', phase, sys.executable, sys.version, sqlite3.sqlite_version,
                      'classic', shell['pr2_classic'], flush=True)
                # Pass no inherited provider, proxy, CLI or daemon credentials.
                env = dict(HOME=scratch, PATH=os.defpath, TMPDIR=scratch, TMP=scratch, TEMP=scratch,
                           PYTHONDONTWRITEBYTECODE='1', LC_ALL='C.UTF-8')
                result = subprocess.run([sys.executable, '-c', child, phase, scratch,
                    *flags, '--sequential=' + opportunity if opportunity else '--sequential=ordinary_volume' if volume else
                    '--sequential=ordinary_usage' if usage else '--sequential=ordinary_return'],
                    input=shell['schema_source'], text=True, env=env)
                print('EXIT ordinary return', phase, result.returncode, flush=True)
                if (phase.endswith((':unread-barrier', *LOST_RETIREMENT, *LOST_CALLBACK, *FAILED_TAKES))
                        or ':join-readback:' in phase
                        or phase.startswith('boot:') and phase.endswith('-missing') or phase.startswith('dynamic:')
                        or phase.startswith(('intact:join-unknown:', 'boot:join-rival:'))):
                    _barrier_reaped(Path(scratch))
                if result.returncode:
                    failures.append((phase, result.returncode))
                    break
        assert not os.path.lexists(scratch)
        print('REMOVED private home', phases, flush=True)
        # Keep every failure. Independent phases can still report their
        # observations, even when a positive control prevents a verdict.
    assert not failures, failures


def _barrier_reaped(home: Path) -> None:
    # Called by the parent after subprocess.run has joined the failed owner.
    # Neither lock may still be held by a surviving private process.
    import fcntl
    with (home / 'daemon.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = home / 'runtime/orgs/scratch/happyranch.db'
        with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=0)) as peer:
            peer.execute('BEGIN IMMEDIATE')
            peer.rollback()
    print('REFUSAL child reaped, private locks released', flush=True)


def _layout(shell: dict, db: Any, stage: str) -> None:
    with db.coherent_read_view() as conn:
        layout = shell['validate_workflow_schema'](conn, expected_org_slug='scratch')
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            _, indexed = session_mode(conn, budget)
        structures = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema "
            "WHERE name IN ('workflow_seq_pending','workflow_seq_live_children')")}
        assert layout == 'J' and len(structures) == 2 * int(indexed) and indexed != shell['pr2_classic']
        print('LAYOUT', stage, layout, 'indexed', indexed, flush=True)


def _serial_capacity(shell: dict) -> None:
    """Size background history only. These native observations cannot prove a manager launch."""
    from scripts.workflow_run_baseline import _batch, _finish as finish_run, _source
    from runtime.workflows.sequential_history import read_sequential_history

    with shell['s5fixture'](admitted=False, source_root=True) as f:
        _layout(shell, f.db, 'serial')
        target = f.source.id
        for count in range(62):
            # One source precedes the measurement series. Insert 32 smaller
            # keys, then 29 larger keys, always draining before the next Start.
            if count:
                _source(f, ('a' if count <= 32 else 'z') + f'-settled-{count:02}')
            stage = 'start'
            try:
                _batch(shell, f, f'serial-{count:02}')
                stage = 'finish'
                finish_run(shell, f)
                assert not f.conn.execute("SELECT 1 FROM workflow_seq_runs WHERE state!='finished'").fetchone()
                stage = 'consume'
                sid = f'serial-return-{count:02}'
                shell['s5newsession'](f, sid)
                notice, = shell['s5page'](f, sid, write=True)['notifications']
                assert notice['run_id'] == f.ids.run_id
                shell['s5consume'](f, sid, dict(action='workflow_wait',
                    consume_notifications=[notice['notification_id']]), lambda: dict(wait=True))
                f.db.update_task(f.source.id, status='completed', block_kind=None,
                                 completed_at=datetime.now(timezone.utc).isoformat())
                if count in (0, 4, 12, 32, 61):
                    stage = 'reopen'
                    with shell['s5reopen'](f) as reader:
                        keys = [r[0] for r in reader.execute(
                            'SELECT source_task_id FROM workflow_seq_source_wait_sets ORDER BY source_task_id')]
                        assert len(keys) == count + 1 and keys.index(target) == min(32, count)
                        consumed, = reader.execute(
                            'SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()
                        assert consumed == len(keys)
                        started = time.monotonic_ns()
                        history = read_sequential_history(reader, expected_org_slug='scratch')
                        assert len(history.run_ids) == len(keys)
                        print('SERIAL distinct finished', count, 'additional, rank', keys.index(target) + 1,
                              'complete read ns', time.monotonic_ns() - started, flush=True)
            except Exception as error:
                cause = error.__cause__
                meter = getattr(cause, 'allowance', None)
                print('SERIAL failure', count, stage, type(error).__name__, getattr(cause, 'dimension', None),
                      [getattr(meter, key, None) for key in ('accepted_rows', 'traversed', 'consumed', 'sql_steps')],
                      flush=True)
                raise


def _background_settings(shell: dict) -> SimpleNamespace:
    """Use only S5's private definition and settings, never its work or mail."""
    with shell['s5fixture'](admitted=False, source_root=True) as sample:
        rows = {}
        with sample.db._lock:
            for table, key in (('definitions', 's3-definition'), ('settings', 's3-settings'),
                               ('settings_operations', 's3-operation')):
                row, = sample.conn.execute(f'SELECT * FROM workflow_seq_{table} WHERE id=?', (key,))
                rows[table] = tuple(row)
        return SimpleNamespace(rows=rows, compiled=sample.compiled, command=sample.command,
                               remaining=sample.remaining)


def _initialize(shell: dict, home: Path, mode: str) -> None:
    if mode == 'volume:none:done':
        _stage_storage(home / 'stage-storage.db')
    runtime = RuntimeDir.init(home / 'runtime')
    runtimes.register(runtime.root)
    root = runtime.orgs_dir / 'scratch'
    shell['_seed_skeleton'](root, from_example=None)
    cap = 'max_revise_rounds: 1\n' if mode.endswith(':capped-child') else ''
    (root / 'org/config.yaml').write_text('reviewer_agents: []\n' + cap)
    (root / 'org/teams.yaml').write_text(
        'teams:\n  engineering:\n    manager: s3_manager\n    workers: [s3_author, s3_alt, s3_review]\n')
    for name in (MANAGER, WORKER, 's3_alt', 's3_review'):
        agent = shell['AgentDef'](name=name, team='engineering',
            role='manager' if name == MANAGER else 'worker', executor='codex', model='gpt-5-target',
            reasoning_effort='high', allow_rules=(), repos={}, enrolled_by=None, enrolled_at_task=None,
            model_provider='qa-private' if name == WORKER and mode in RECOVERY_CASES else None,
            enrolled_at=None, system_prompt='Private ordinary return test')
        (root / 'org/agents' / (name + '.md')).write_text(shell['render_agent_text'](agent))
    paths = shell['OrgPaths'](root)
    with closing(shell['initialize_fresh_org_database'](paths.db_path, expected_org_slug='scratch')) as db:
        shell['initialize_fresh_reviewer_agents'](paths, db)
        _layout(shell, db, 'creation')
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'ordinary_stage_*'").fetchone()
        if mode.endswith((':absent-names', ':broken-lookup')):
            from runtime.infrastructure.team_move_store import install_team_move_schema
            install_team_move_schema(db, org_slug='scratch')
            if mode.endswith(':broken-lookup'):
                db.install_stage_lookup()
                with db.workflow_schema_transaction() as conn:
                    conn.execute('DROP INDEX ordinary_stage_agent_cell_task_json').close()
        if mode.endswith(':dense-7417') and not mode.startswith('periodic:'):
            # Untouched pre-extension records, including a BLOB and an ID gap.
            with db.workflow_schema_transaction() as conn:
                for i in (1, 3, 4):
                    conn.execute("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                                 "VALUES ('foreign','peer','authority_policy_v2_result_stage',?,'old')",
                                 (json.dumps(dict(result_id=-i)).encode(),)).close()
                    if i == 1:
                        conn.execute("INSERT INTO audit_log(task_id,agent,action,timestamp) "
                                     "VALUES ('foreign','peer','unrelated','old')").close()
    if mode.endswith((':busy', ':early-tick', ':paid-race-put', ':paid-race-match', '@peer', *PAIRED_BOOT)):
        peer = runtime.orgs_dir / 'peer'
        shell['_seed_skeleton'](peer, from_example=None)
        paths = shell['OrgPaths'](peer)
        with closing(shell['initialize_fresh_org_database'](paths.db_path, expected_org_slug='peer')) as db:
            shell['initialize_fresh_reviewer_agents'](paths, db)
    binary = home / 'private-codex'
    binary.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
    binary.chmod(0o700)
    set_binary('codex', validate_binary(str(binary)))
    (home / 'daemon.token').write_text('synthetic-setup-founder')
    port_file().write_text('43210')


def _rename_unused(f: Any) -> None:
    # Same transaction as the definition route. For the between case the
    # delegate has been audited but its validation writer has not opened.
    db = f.db
    with db._lock, db._attribute_writer():
        before = db.get_task_attribute_definition(f.alias_id)
        assert before['key'] == 'prior' and before['first_used_at'] is None
        after = db._update_task_attribute_definition_uncommitted(f.alias_id, expected_version=1, key='current')
        db._audit_task_attribute_definition_uncommitted('update', before, after)
        assert after['version'] == 2 and after['first_used_at'] is None


async def _configure(shell: dict, f: Any) -> None:
    shell['schema2_routing_fixture'](f.db)
    for name in (MANAGER, WORKER, 's3_alt', 's3_review'):
        workspace = f.root / 'workspaces' / name
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / 'AGENTS.md').write_text('Private synthetic instructions.\n')
        (workspace / 'CLAUDE.md').symlink_to('AGENTS.md')
        marker = f.org.orchestrator._readiness_marker(workspace, 'codex')
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text('Private initialized workspace.\n')
    if f.scenario in ('spent', 'attribute-edit') or f.variant in ALLOCATIONS:
        f.db.create_task_attribute_definition(type='string', key='label', name='Label')
    if f.prior in PRIOR_ALIASES:
        url = API.removesuffix('/tasks') + '/task-attributes/definitions'
        response = await f.client.post(url, headers=f.auth,
                                       json=dict(expected_version=0, type='string', key='prior', name='Label'))
        assert response.status_code == 201, response.status_code
        f.alias_id = response.json()['definition']['definition_id']
        if f.prior != 'aliases-between':
            _rename_unused(f)
    if f.prior in PRIOR_DOUBLE:
        f.levels = [f.db.create_task_attribute_definition(type='string', key=key, name=key)
                    for key in ('level1', 'level3' if f.prior in PRIOR_MIDDLE else 'level2')]
        f.drift = 'archive'
    if f.prior == 'late-feedback' or f.variant in (*DIRECT_ARCHIVE, *CARRIER_ARCHIVE, 'legacy-joint'):
        f.drift = f.variant.split('-', 1)[1].removesuffix('-later')
        if f.variant in ('prior-carrier-later', 'legacy-joint'):
            f.drift = 'mixed'
        f.definition = f.db.create_task_attribute_definition(
            type='numeric' if f.drift == 'numeric' else 'string', key='label', name='Label',
            constraints={'max_length': 3} if f.drift == 'before-proposal' else {})
        if f.drift == 'before-proposal':
            f.definition = f.db.update_task_attribute_definition(f.definition['definition_id'], expected_version=1,
                                                                 constraints={'max_length': 4})
        f.proposal = {'label': 'private'}
        if f.drift in DRIFT:
            f.proposal = {'label': 1.5 if f.drift == 'numeric' else 'four'}
            if f.drift not in ('limit', 'renamed', 'boolean', 'numeric'):
                f.retired_key = f.db.create_task_attribute_definition(type='string', key='retired', name='Retired')
                f.neighbour = f.db.create_task_attribute_definition(type='boolean', key='valid', name='Valid')
                f.proposal = {'retired': 'first', 'valid': False, **f.proposal}
    if f.variant in (*ALLOCATIONS, *PIPELINES, *CARRIER_FAILURES):
        f.db.create_task_attribute_definition(type='string', key='extra', name='Extra')
        f.refs = []
        if f.variant != 'initial':
            for i in range(2 + int(f.variant in ADMISSION_FAILURES)):
                name = f'note-{i}.txt'
                uploaded = await f.client.post(f'{API}/attachments', headers=f.auth, params={'agent': MANAGER},
                    files={'file': (name, f'Private {i}'.encode(), 'text/plain')})
                assert uploaded.status_code == 200 and uploaded.json()['uploaded_by'] == MANAGER
                f.refs.append(dict(display_name=name, storage_key=uploaded.json()['storage_key']))
            assert f.refs[0]['storage_key'] != f.refs[1]['storage_key']
            if f.variant in ADMISSION_FAILURES:
                f.future = f.refs.pop()
    if f.scenario in ATTRIBUTE_CASES:
        for key in ('extra', 'another'):
            f.db.create_task_attribute_definition(type='string', key=key, name=key.title())
    if f.scenario != 'legacy' and f.variant not in LEGACY_FAILURES:
        selector = f.db.ensure_authority_selector('engineering')
        f.db.create_and_activate_authority_policy_v2(dict(team='engineering', policy_id='return-policy',
            title='Private return', create_request_id='return-create', activation_request_id='return-activate',
            based_on_selector_id=selector.selector_id, expected_selector_id=selector.selector_id,
            action='bootstrap', what_to_escalate='Uncertain authority', what_not_to_escalate='Ordinary work'))
    f.coordinator.synchronize_all_dependencies()
    f.org.workflow_authority.publish_current(publisher='private-ordinary-return')
    save = shell['setup_command'](f, 'return-save')
    await shell['setup_put'](f, save)
    allowed = await shell['setup_put'](f, shell['setup_admission'](save, 'return-allow', 1))
    f.settings = {f.primary: allowed.json()['original']}


def _assessment(binding: dict, task_id: str, sid: str) -> dict:
    assert binding['mode'] == 'v2'
    keys = ('activation_id', 'contract_digest', 'contract_id', 'contract_version', 'executor_kind',
            'model_id', 'policy_digest', 'policy_version', 'provider_id', 'release_id')
    return dict({key: binding[key] for key in keys}, root_task_id=task_id,
        manager_session_id=sid, activation_epoch=binding['selector_epoch'],
        what_to_escalate=dict(applicability='does_not_apply', confidence=100, uncertainty_codes=[]),
        what_not_to_escalate=dict(applicability='applies', confidence=100, uncertainty_codes=[]))


async def _callback(shell: dict, f: Any, sid: str, prompt: str) -> None:
    task_id, agent = f.org.sessions.get_by_session(sid)
    task = f.db.get_task(task_id)
    assert task.current_session_id == sid and task.assigned_agent == agent
    with closing(sqlite3.connect(f.db_path.as_uri() + '?mode=ro', uri=True)) as reader:
        assert reader.execute('SELECT status,current_session_id,orchestration_step_count '
            'FROM tasks WHERE id=?', (task_id,)).fetchone() == ('in_progress', sid, task.orchestration_step_count)
    binding = load_session_policy_binding(db=f.db, task_id=task_id, agent_name=agent, session_id=sid)
    body = dict(agent=agent, session_id=sid, status='completed', confidence=80, output_summary='Private return')
    if f.mode == 'linked':
        assert agent == WORKER and task.dispatched_from_thread_id == 'THR-private'
        action = 'linked'
        body['decision'] = dict(action='done', summary='Private linked return')
    elif f.prior in PRIOR_SAVED and task_id == getattr(f, 'target', None):
        assert agent == 's3_alt' and task.task_type == 'task' and task.parent_task_id is None
        assert binding is None and f.handles[sid].poll() is None
        assert f.db.get_task(f.sibling).status == 'pending' and f.feedback_writes
        action = 'external'
        assert prompt.count('Independent work') >= 1 and f.org.sessions.get_active(task_id, agent) == sid
        assert not f.org.sessions.is_recovery_session(task_id, agent, sid)
        assert f.db.get_latest_completion_report(task_id) is None
        body['decision'] = (dict(action='delegate', agent=agent, prompt='Process next item')
                            if f.prior == 'retry-proposal' else dict(action='done', summary='Independent result'))
        f.x_post = json.loads(json.dumps(body))
    elif task_id == getattr(f, 'outer', None):
        assert task.parent_task_id is None and agent == MANAGER and task.block_kind is None
        body['manager_self_evaluation'] = _assessment(binding, task_id, sid)
        if task.orchestration_step_count == 1:
            action = 'fanout'
            body['decision'] = dict(action='fanout', width_cap_ack=2, children=[
                dict(agent='s3_alt', prompt='First sibling'), dict(agent=MANAGER, prompt='Nested manager')])
        else:
            action = 'join'
            assert task.orchestration_step_count == 2 and task.active_fanout is None
            assert f.db.get_task(f.parent).status == 'completed'
            joins = [e['payload'] for e in f.db.get_audit_logs(task_id) if e['action'] == 'fanout_join']
            assert len(joins) == 1 and joins[0]['children_ids'] == [f.sibling, f.parent]
            assert f.sibling in prompt and f.parent in prompt
            body['decision'] = dict(action='done', summary='Joined both children')
    elif task_id in getattr(f, 'pipeline_legs', ()):
        assert task.parent_task_id == f.carrier and task.task_type == 'subtask'
        first = task_id == f.pipeline_legs[0]
        first_agent = WORKER if f.variant == 'plain-prior-stop' or f.prior in PRIOR_REPEAT else 's3_alt'
        assert agent == (first_agent if first else 's3_review')
        if not first:
            assert f.pipeline_legs[0] in prompt and 'Private return' in prompt
        action = 'pipeline-first' if first else 'pipeline-last'
        body['verdict'] = 'APPROVE'
    elif task_id == getattr(f, 'peer_worker', None):
        assert task.parent_task_id == f.parent and task.task_type == 'subtask' and agent == 's3_alt'
        action = 'peer'
        body.update(confidence=0, verdict='APPROVE')
    elif task_id == getattr(f, 'middle', None) and f.prior in PRIOR_MIDDLE:
        assert task.parent_task_id == f.sibling and task.task_type == 'subtask'
        assert task.brief == 'Middle work' and agent == WORKER
        assert binding is None and 'Middle work' in prompt and not f.db.get_children(task_id)
        action = 'middle'
        if f.prior == 'middle-wait':
            from runtime.models import JobRecord
            assert task.orchestration_step_count in (1, 2)
            if task.orchestration_step_count == 1:
                assert 'BLOCKED-JOBS-RESULTS' not in prompt
                f.db.insert_job(JobRecord(id='JOB-999', task_id=task_id, agent_name=WORKER, title='private',
                    interpreter='bash', created_at=datetime.now(timezone.utc).isoformat(),
                    rationale='wait', script_text='true', status='running'))
                _complete_job(f, 'JOB-999')
                body.update(status='blocked', output_summary='Wait', waiting_on_job_ids=['JOB-999'])
                f.y_post = json.loads(json.dumps(body))
                action = 'middle-wait'
            else:
                assert sid != f.y_post['session_id'] and prompt.count('BLOCKED-JOBS-RESULTS (system)') == 1
                assert 'JOB-999  completed (exit 0)' in prompt
                assert all(f'happyranch jobs {verb} JOB-999' in prompt for verb in ('show', 'output'))
                owner, = [c for c in f.commits if c.session_id == sid]
                assert owner.admitted and owner.attempt_committed and f.handles[sid].poll() is None
                with closing(_reader(f)) as peer:
                    assert not peer.execute('SELECT 1 FROM task_results WHERE session_id=?', (sid,)).fetchone()
                    _wait_journal(f, peer, owner, f.y_resume)
    elif task_id == getattr(f, 'inner', None):
        assert task.parent_task_id == f.sibling and task.task_type == 'subtask'
        action = 'inner'
        if (f.variant in (*PIPELINES, *CARRIER_FAILURES, 'prior-carrier-later', 'sole-prior-carrier')
                or f.prior in PRIOR_CLEARS or task_id == getattr(f, 'joint_trigger', None)):
            assert agent == ('s3_review' if f.prior in PRIOR_DOUBLE and len(f.triggers) == 2 else 's3_alt')
            if f.prior in PRIOR_DOUBLE and len(f.triggers) == 1:
                with closing(sqlite3.connect(f.db_path)) as writer, writer:
                    f.trigger_gap, = writer.execute("UPDATE sqlite_sequence SET seq=seq+1 WHERE name='audit_log' "
                                                    "RETURNING seq").fetchone()
            body['verdict'] = 'APPROVE'
    elif task_id == getattr(f, 'tail_inner', None):
        assert task.parent_task_id == f.sibling and task.task_type == 'subtask' and agent == 's3_alt'
        assert f.last_inner in prompt and 'Private return' in prompt
        action = 'tail-inner'
        body['verdict'] = 'APPROVE'
    elif task_id == getattr(f, 'last_inner', None):
        assert task.parent_task_id == f.sibling and task.task_type == 'subtask' and agent == 's3_review'
        assert f.inner in prompt and 'Private return' in prompt
        action = 'last-inner'
        if f.variant == 'pipeline-failed':
            body.update(status='blocked', confidence=0, output_summary='Private inner blocker')
        else:
            body['verdict'] = 'REQUEST_CHANGES' if f.variant == 'pipeline-mismatch' else 'APPROVE'
    elif (f.variant in ('manager-child', 'superseded', *MANAGER_FAILURES)
          or f.prior in PRIOR_DISPLAY) and task_id == getattr(f, 'sibling', None):
        assert agent == MANAGER and task.task_type == 'task' and task.parent_task_id == f.parent
        if f.variant in LEGACY_FAILURES:
            assert binding == dict(session_id=sid, mode='legacy_static')
        else:
            body['manager_self_evaluation'] = _assessment(binding, task_id, sid)
        step = task.orchestration_step_count
        if f.prior == 'wait-delayed':
            if step == 3:
                await _inert_notice(f, sid)
        elif f.prior in PRIOR_WAITS and 2 <= step <= PRIOR_WAITS[f.prior] + 1:
            from runtime.daemon.jobs_runner import fire_resume_check_for_job
            before = _attempts(f)
            fire_resume_check_for_job(f.org, _resume_payload(f, step - 1)['blocking_job_ids'][0])
            assert _attempts(f) == before and not f.queue._queue.qsize()
        if step <= PRIOR_WAITS.get(f.prior, 0):
            action = 'inner-wait'
            await _wait_post(f, body, step)
        elif step == 1 or f.prior in PRIOR_FEEDBACK:
            action = 'inner-delegate'
            if f.variant in MANAGER_FAILURES or f.prior in PRIOR_DISPLAY:
                body['confidence'] = 63
            body['decision'] = dict(action='delegate', agent='s3_alt', prompt='Inner work')
            if f.prior == 'aliases-current':
                body['decision']['attributes'] = {'current': 'two'}
            if f.prior in PRIOR_FEEDBACK:
                if f.prior in PRIOR_MIDDLE and step == 2:
                    body['decision'].update(agent=WORKER, prompt='Middle work')
                elif f.prior in PRIOR_CLEARS:
                    if f.prior in PRIOR_DOUBLE:
                        index = len(f.triggers)
                        f.definition = f.levels[index]
                        f.proposal = {f'level{step}': 'private'}
                        body['decision']['agent'] = ('s3_alt', 's3_review')[index]
                        if f.prior in PRIOR_MIDDLE:
                            body['decision']['prompt'] = f'Trigger {step}'
                            if step == 3:
                                assert f.middle in prompt and 'Private return' in prompt
                                assert 'BLOCKED-JOBS-RESULTS' not in prompt and 'JOB-999' not in prompt
                    body['decision'].update(expect_verdict='APPROVE', then=[
                        dict(agent=WORKER if step > 1 else 's3_review', prompt='Must not run',
                             expect_verdict='APPROVE', attributes=f.proposal)])
                elif f.prior in PRIOR_ALIASES:
                    values = {'prior': 'one'}
                    if f.prior != 'aliases-old':
                        values['current'] = 'two'
                    body['decision']['attributes'] = values
                elif f.prior == 'retry-fanout':
                    body['decision'] = dict(action='fanout', width_cap_ack=2, children=[
                        dict(agent='s3_alt', prompt='Inner work', revisit_of_task_id=task_id),
                        dict(agent='s3_review', prompt='Other work', revisit_of_task_id=f.parent)])
                elif f.prior == 'retry-self':
                    body['decision']['revisit_of_task_id'] = task_id
                elif f.prior in (*PRIOR_EXTERNAL, *PRIOR_LOOKUPS, 'retry-earlier'):
                    body['decision']['revisit_of_task_id'] = f.target
                elif f.prior == 'marked-feedback' and step in (1, 3):
                    body['decision']['attachments'] = [dict(display_name='Missing', storage_key=f'absent-{step}')]
                else:
                    body['decision']['revisit_of_task_id'] = f.parent
                if step == 1 + PRIOR_WAITS.get(f.prior, 0):
                    # Leave a hole before the first rejected delegate. No receipt is removed.
                    with closing(sqlite3.connect(f.db_path)) as writer, writer:
                        f.hole, = writer.execute("UPDATE sqlite_sequence SET seq=seq+1 WHERE name='audit_log' "
                                                 "RETURNING seq").fetchone()
                assert binding['mode'] == 'v2' and len(f.bound_posts) == step - 1 - len(f.wait_posts)
                f.bound_posts.append(json.loads(json.dumps(body)))
        else:
            assert task.orchestration_step_count == 2 and f.inner in prompt
            action = 'inner-done'
            if f.variant == 'manager-escalate':
                body['manager_self_evaluation']['what_to_escalate']['applicability'] = 'applies'
                body['manager_self_evaluation']['what_not_to_escalate']['applicability'] = 'does_not_apply'
                # Only a root callback composes the reason from the five fields.
                body.update(confidence=71, decision=dict(action='escalate', escalation=ESCALATION,
                                                         reason=QUESTION), output_summary=ANSWER)
            elif f.variant in ('legacy-escalate', 'legacy-explicit', 'legacy-joint'):
                reason = ('Task owner legacy output_summary parsed as non-object JSON; expected a decision object. Got: list'
                          if f.variant == 'legacy-explicit' else 'Need direction')
                body.update(confidence=71, decision=dict(action='escalate', reason=reason))
            elif f.variant in ('manager-supersede', 'legacy-supersede'):
                body.update(confidence=72, decision=dict(action='supersede', successor_brief='No successor',
                    rationale='Repeat failed work', attestation=dict(recovery_reason='Failed work',
                        policy_product_intent_unchanged=True, no_budget_or_external_commitment=True,
                        no_permission_or_cross_team_change=True,
                        no_schema_auth_security_privacy_or_data_access_change=True, no_unresolved_founder_gate=True)))
            else:
                body['decision'] = dict(action='done', summary='Manager finished')
                body.update(confidence=74, output_dir='output/child')
            if f.variant in LEGACY_FAILURES:
                f.legacy = body.pop('decision')
                body['output_summary'] = json.dumps(f.legacy)
                assert 'manager_self_evaluation' not in body
    elif task_id == getattr(f, 'sibling', None):
        action = 'sibling'
        assert agent == (WORKER if f.variant == 'retry-blocked' else 's3_alt')
        assert task.parent_task_id == getattr(f, 'outer', f.parent)
        if f.variant in BLOCKED_MEMBERS:
            body.update(status='blocked', confidence=0, output_summary='Private peer blocker')
    elif task_id == f.parent:
        assert task.team == 'engineering' and agent == MANAGER and task.block_kind is None
        if f.scenario == 'legacy' or f.variant in LEGACY_FAILURES:
            assert binding == dict(session_id=sid, mode='legacy_static')
        else:
            body['manager_self_evaluation'] = _assessment(binding, task_id, sid)
        f.source = task
        if task.orchestration_step_count == 4 and f.variant in ('prior-carrier-later', 'sole-prior-carrier'):
            _terminal_context(f, prompt, prior=True)
        if hasattr(f, 'commits') and task.orchestration_step_count == getattr(f, 'step', -2) + 1:
            _live_claim(f, sid, binding)
            if f.scenario in RECOVERED_FANOUT:
                assert all(key in prompt for key in f.members)
            if f.prior:
                _prior_fanout_input(f, prompt, sid)
            if f.prior and f.step == 3:
                assert f.actions == ['delegate', 'done']
            elif f.prior in PRIOR_REPEAT and f.step == 4:
                assert f.actions == ['delegate', 'done']
            elif f.variant in (*BLOCKED_MEMBERS, *INNER_MEMBERS, *STOPPED_MEMBERS, *DIRECT_TERMINALS):
                _terminal_context(f, prompt)
            if f.scenario == 'nested':
                _outer_waiting(f)
            if f.scenario in ('refused-child', RIVAL, HISTORICAL, *PAUSED_REFUSALS):
                assert 'launch_refused: bounded_admission' in prompt
            if f.scenario in FAILED_CHILDREN or f.variant == 'plain-prior-stop' and f.step == 4:
                _prior_steps(f, prompt)
            if f.phase == 'collision' and f.scenario == 'live':
                f.at_input.set()
                await asyncio.wait_for(f.continue_input.wait(), 12)
            if f.phase == 'periodic':
                await _periodic(f)
                assert not f.queue._queue.qsize()
        action = f.actions.pop(0)
        if ((f.scenario == 'retry-child' and action in ('invalid-link', 'retry'))
                or (f.scenario == 'lineage-child' and action == 'remote-retry')):
            _pending_input(f, task, sid, binding, prompt)
        if action == 'causal':
            assert body['manager_self_evaluation']['what_not_to_escalate']['applicability'] == 'applies'
            body.update(decision=dict(action='escalate', escalation=ESCALATION), output_summary=ANSWER)
        elif action == 'mail-start':
            body['decision'] = await shell['dr_compose'](f, count=2, overrides=dict(operation_key='later-start'))
        elif action == 'mail-wait':
            body['decision'] = await _mail_wait(f, sid, prompt)
        elif action == 'start':
            paired = f.variant in PAIRED_BOOT or f.scenario == JOIN_EVENT
            overrides = dict(operation_key='start-' + f.parent) if paired else None
            body['decision'] = await shell['dr_compose'](f, overrides=overrides)
        elif action == 'wait':
            notice, = f.conn.execute('SELECT run_id,notification_id FROM workflow_seq_inbox '
                                     'WHERE initiator_task_id=?', (f.parent,))
            assert notice[1] in prompt
            body['decision'] = dict(action='workflow_wait', run_ids=[notice[0]], consume_notifications=[notice[1]])
        elif action in ('delegate', 'missing-link', 'invalid-link', 'retry', 'over-depth', 'remote-retry'):
            if f.scenario in ('spent', 'later') and f.entries[-1][0] == 'causal':
                _pending_input(f, task, sid, binding, prompt, tagged=True)
                if f.cut == 'returned':
                    _returned(f)
            body['decision'] = dict(action='delegate', agent=WORKER, prompt='ordinary work')
            if f.scenario in RECOVERED_FANOUT:
                members = [dict(agent=WORKER, prompt='Recover the worker'), dict(agent='s3_alt', prompt='Sibling')]
                if f.scenario == 'recovered-last':
                    members.reverse()
                body['decision'] = dict(action='fanout', width_cap_ack=2, children=members)
                if f.variant == 'cancelled':
                    body['decision']['join_summary'] = 'Compare both reports'
                if f.variant in (*INNER_MEMBERS, 'superseded'):
                    body['decision']['join_summary'] = 'Compare both reports'
                    if f.variant in ('manager-child', 'superseded', *MANAGER_FAILURES):
                        manager, = [m for m in members if m['agent'] == 's3_alt']
                        manager.update(agent=MANAGER, prompt='Own the inner work')
                    else:
                        members[-1].update(expect_verdict='APPROVE', attachments=f.refs, reasoning_effort='medium')
                        if f.variant != 'expect-only':
                            members[-1]['then'] = [dict(agent='s3_review', prompt='Finish the pipeline',
                                expect_verdict='APPROVE', reasoning_effort='low')]
                            if f.variant == 'pipeline-sparse':
                                members[-1]['then'].append(dict(agent='s3_alt', prompt='Check last edge',
                                                              expect_verdict='APPROVE'))
            if f.prior and task.orchestration_step_count == 3:
                if f.prior in PRIOR_DISPLAY:
                    members = [dict(agent='s3_alt', prompt='Earlier carrier', expect_verdict='APPROVE',
                                    then=[dict(agent='s3_review', prompt='Finish', expect_verdict='APPROVE')]),
                               dict(agent=MANAGER, prompt='Own the inner work')]
                    if f.variant == 'plain-prior-stop' or f.prior in PRIOR_REPEAT:
                        members[0].update(agent=WORKER, prompt='ordinary work')
                else:
                    assert f.prior in PRIOR_WORKERS
                    members = [dict(agent=WORKER, prompt='ordinary work'), dict(agent='s3_alt', prompt='Peer')]
                    if f.prior == 'mixed':
                        members.append(dict(agent='s3_review', prompt='Exhausted peer'))
                    elif f.prior != 'cancel-first':
                        members.reverse()
                body['decision'] = dict(action='fanout', width_cap_ack=len(members),
                                        join_summary='Compare both reports', children=members)
            elif f.variant == 'legacy-joint':
                body['decision'] = dict(action='fanout', width_cap_ack=2, join_summary='Compare both reports',
                    children=[dict(agent='s3_alt', prompt='Earlier carrier', expect_verdict='APPROVE',
                                   then=[dict(agent='s3_review', prompt='Must not run',
                                              expect_verdict='APPROVE', attributes=f.proposal)]),
                              dict(agent=MANAGER, prompt='Own the inner work')])
            elif f.variant in HISTORY and task.orchestration_step_count == 3 and f.variant != 'direct-archive-history':
                if f.variant in ('prior-carrier-later', 'sole-prior-carrier'):
                    body['decision'] = dict(action='fanout', width_cap_ack=2, join_summary='Compare both reports',
                        children=[dict(agent=WORKER, prompt='Earlier peer'),
                                  dict(agent='s3_alt', prompt='Earlier carrier', expect_verdict='APPROVE',
                                       then=[dict(agent='s3_review', prompt='Finish', expect_verdict='APPROVE')])])
                elif f.variant not in ('prior-retry', 'retry-stop'):
                    body['decision'].update(expect_verdict='APPROVE',
                                            then=[dict(agent='s3_review', prompt='Must not run')])
            elif f.variant in SOLE:
                if f.prior not in PRIOR_REPEAT or task.orchestration_step_count != 4:
                    body['decision']['expect_verdict'] = '' if f.variant == 'sole-empty' else 'APPROVE'
                if f.variant in ('sole-empty', 'sole-mismatch', 'sole-refused'):
                    body['decision']['then'] = []
            elif f.variant in (*DIRECT_TERMINALS, *CARRIER_FAILURES):
                target = members[-1] if f.variant in CARRIER_FAILURES else body['decision']
                target['expect_verdict'] = 'APPROVE'
                future = dict(agent='s3_review', prompt='Must not run', expect_verdict='APPROVE')
                if f.variant in (*DIRECT_ARCHIVE, *CARRIER_ARCHIVE):
                    future['attributes'] = f.proposal
                if f.variant in ADMISSION_FAILURES:
                    future['attachments'] = [f.future]
                target['then'] = [future]
                if f.variant.endswith('-later'):
                    target['then'].insert(0, dict(agent='s3_review' if f.variant in CARRIER_FAILURES else 's3_alt',
                                                  prompt='Continue', expect_verdict='APPROVE'))
            if f.scenario in (*RECOVERED_THEN, JOIN_EVENT):
                if f.scenario == 'recovered-mismatch':
                    body['decision']['expect_verdict'] = 'APPROVE'
                body['decision']['then'] = [dict(agent='s3_alt', prompt='Continue the recovered work')]
                if f.scenario == 'recovered-then' and (f.loss.startswith(('last-', 'join-')) or f.loss == 'unpaid'):
                    body['decision']['then'][0]['expect_verdict'] = 'APPROVE'
                if f.scenario == 'recovered-final':
                    body['decision']['agent'] = 's3_alt'
                    body['decision']['then'][0]['agent'] = WORKER
            if f.variant in ALLOCATIONS:
                target = members[-1] if f.scenario == 'recovered-last' else body['decision']['then'][0]
                assert target['agent'] == WORKER
                if f.variant != 'links':
                    target['attributes'] = {'label': 'private'}
                if f.refs:
                    target['attachments'] = f.refs
                if f.variant == 'combined':
                    target['reasoning_effort'] = 'medium'
            if f.variant in RETRY_SELECTIONS:
                target = members[0] if f.scenario == 'recovered-last' else body['decision']
                assert target['agent'] == 's3_alt'
                target.update(RETRY_SELECTIONS[f.variant][0], revisit_of_task_id=f.remote)
            if f.variant in BLOCKED_MEMBERS:
                if f.scenario in RECOVERED_FANOUT:
                    body['decision']['join_summary'] = 'Compare both reports'
                    first, = [m for m in members if m['agent'] == WORKER]
                    peer, = [m for m in members if m is not first]
                else:
                    first = body['decision']
                    peer, = first['then']
                    first['then'].append(dict(agent='s3_review', prompt='Must not run'))
                if f.variant == 'retry-blocked':
                    first['revisit_of_task_id'] = f.remote
                    peer['agent'] = WORKER
            if f.scenario in ('spent', 'attribute-edit'):
                body['decision']['attributes'] = {'label': 'private'}
            if f.scenario == 'legacy':
                body['output_summary'] = json.dumps(body.pop('decision'))
            if action in ('over-depth', 'remote-retry'):
                body['decision']['revisit_of_task_id'] = f.too_far if action == 'over-depth' else f.remote
            if action == 'invalid-link':
                body['decision']['revisit_of_task_id'] = f.parent
            if action == 'retry':
                body['decision']['revisit_of_task_id'] = f.failed_child
            if task.orchestration_step_count == 4 and (f.variant in ('prior-retry', 'retry-stop') or f.prior == 'failed'):
                body['decision']['revisit_of_task_id'] = f.older
        else:
            assert action == f.ending and task.orchestration_step_count == f.step + 1
            if f.phase != 'ordinary':
                assert f.snapshots.count(sid) == 1
                assert classify_task(f.db, task_id, org_slug='scratch').kind == 'seq_source_wait_set'
                with f.db.coherent_read_view() as conn:
                    page = sequential_initiator.delivered_page(conn, task_id, agent, sid)
                assert page == dict(notifications=[], cursor=None)
                assert f.pages[sid] == page
                rendered = prompt.split('Workflow events (stored delivery for this session):\n', 1)[1]
                # The executor gets role_guidance as an indented block scalar.
                delivery = json.loads(rendered.splitlines()[0])
                assert delivery['page'] == page
                assert not delivery['ordinary_outstanding'] and not delivery['unfinished_runs']
            if action == 'escalate':
                assert f.org.orchestrator._notifier is None
                assert task.parent_task_id is task.dispatched_from_thread_id is task.revisit_of_task_id is None
                assessment = body['manager_self_evaluation']
                assessment['what_to_escalate']['applicability'] = 'applies'
                assessment['what_not_to_escalate']['applicability'] = 'does_not_apply'
                f.assessment = assessment
                body.update(decision=dict(action='escalate', escalation=ESCALATION), output_summary=ANSWER)
            else:
                body['decision'] = dict(action='done', summary='Ordinary work complete')
    elif task_id == getattr(f, 'next_leg', None):
        assert agent == (WORKER if f.variant == 'retry-blocked' else 's3_alt') and task.parent_task_id == f.parent
        assert f.children[0] in prompt and 'Private return' in prompt
        action = 'next-leg'
        if f.variant in DIRECT_TERMINALS:
            body['verdict'] = 'APPROVE'
        if f.variant in BLOCKED_MEMBERS:
            body.update(status='blocked', confidence=0, output_summary='Private peer blocker')
        if f.loss.startswith(('last-', 'join-')) or f.loss == 'unpaid':
            body['verdict'] = 'REQUEST_CHANGES' if f.loss == 'last-mismatch' else 'APPROVE'
    elif task_id in f.children:
        assert agent == WORKER and task.parent_task_id == f.parent
        action = 'child'
        if f.variant in DIRECT_TERMINALS and not (f.prior in PRIOR_REPEAT and f.step == 4):
            body['verdict'] = 'REQUEST_CHANGES' if f.variant == 'direct-archive-history' and not hasattr(f, 'older') else 'APPROVE'
        if f.variant in SOLE_RESULTS:
            if SOLE_RESULTS[f.variant] is None:
                del body['verdict']
            else:
                body['verdict'] = SOLE_RESULTS[f.variant]
        if f.scenario in ('large', 'combined') or f.scenario.startswith('dense-'):
            body['output_summary'] = 'w' * 65536
        if task_id == getattr(f, 'failed_child', None):
            body.update(status='blocked', confidence=0, output_summary='Private child blocker')
    else:
        visit, = f.conn.execute('SELECT * FROM workflow_seq_visits WHERE task_id=?', (task_id,))
        action = visit['node_id']
        assert binding is None and 'workflow-sequential-node-brief@2' in prompt
        assert (visit['principal'], visit['session_id'], visit['state']) == (agent, sid, 'running')
        run, = f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (visit['run_id'],))
        assert (run['active_visit_id'], run['progress']) == (visit['id'], 'executing')
        if task_id == getattr(f, 'last_visit', None):
            f.last_sid = sid
            f.last_taken.set()
            await asyncio.wait_for(f.release_last.wait(), 15)
        body['output_summary'] = shell['s4bytes'](dict(format='workflow-sequential-callback@2',
            outcome=OUTCOMES[action], content_base64=base64.b64encode(b'{"synthetic":true}').decode(),
            findings=[])).decode()
    probe = f.scenario in ('manager-tail', 'child-tail') and action in ('delegate', 'child')
    if probe:
        await _active_producer(f, task_id, sid, 'input')
    if f.cut and action == 'escalate':
        _prior_attempts(f)
    if f.cut == 'admit' and action == 'escalate':
        await _admission_cut(f, body, binding)
    response = await f.client.post(API + '/' + task_id + '/completion', headers=f.auth, json=body)
    if f.cut == 'admit' and action == 'escalate':
        assert response.status_code == 200
        await _admission_replay(f, body)
    assert response.status_code == 200, (action, response.status_code)
    f.clock.append(('report', task_id, time.monotonic_ns()))
    if hasattr(f, 'views') and task_id in f.children:
        f.sampling = True
    if probe:
        await _active_producer(f, task_id, sid, 'reported')
    row, = f.conn.execute('SELECT id FROM task_results WHERE task_id=? AND agent=? AND session_id=?',
        (task_id, agent, sid))
    assert type(row[0]) is int
    f.entries.append((action, task_id, sid, row[0]))
    print('ENTRY callback', action, task_id, agent, sid, task.orchestration_step_count, row[0], flush=True)


def _child_snapshot(shell: dict, f: Any, child: str, stage: str) -> tuple:
    # One independent committed view per observation. Close it before the
    # original consumer runs, including on an assertion failure.
    with shell['usage_reader'](f) as reader:
        reader.execute('BEGIN')
        # The ordinary completion report precedes recovery consumption.
        # A plain completion and a landed origin have no second writer.
        if stage == 'entry' or (stage == 'retired' and f.mode in ('ordinary', 'landed')):
            assert reader.execute("SELECT count(*) FROM audit_log WHERE task_id=? AND action='completion_report'",
                                  (child,)).fetchone()[0] == 1
        reports = reader.execute(
            "SELECT id,task_id,agent,action,payload,timestamp FROM audit_log "
            "WHERE task_id=? AND action='completion_report' ORDER BY id", (child,)).fetchall()
        results = reader.execute(
            'SELECT id,typeof(id),agent,session_id,status,output_summary,* FROM task_results WHERE task_id=? ORDER BY id',
            (child,)).fetchall()
        ledger = reader.execute(
            'SELECT agent,origin_session_id,recovery_session_id,accepted_result_session_id,'
            'accepted_result_id,typeof(accepted_result_id),state FROM task_completion_recoveries WHERE task_id=?',
            (child,)).fetchall()
        task = reader.execute('SELECT assigned_agent,current_session_id,status FROM tasks WHERE id=?',
                              (child,)).fetchone()
    print('A7 raw', f.mode, stage, 'reports', len(reports), 'results', len(results),
          'claims', len(ledger), 'task', task[2], flush=True)
    return reports, results, ledger, task


def _check_consumption(f: Any, child: str) -> None:
    (arguments, before, changed, after), = f.consumptions
    _, task, sid, result_id = f.entries[-1]
    assert task == child and type(result_id) is int and f.launches == [f.origin, sid]
    assert changed is True and f.committed == after
    assert (arguments['task_id'], arguments['agent'], arguments['session_id'],
            arguments['result_row_id']) == (child, WORKER, sid, result_id)
    assert type(arguments['result_row_id']) is int
    expected = dict(task_id=child, agent=WORKER, status='completed', confidence=80,
                    output_summary='Private return', verdict=None, decision=None,
                    manager_self_evaluation=None, risks_flagged=[], dependencies=[],
                    suggested_reviewer_focus=[], output_dir=None, waiting_on_job_ids=[], local_ci=None)
    assert arguments['completion_payload'] == expected
    result, = f.accepted[1]
    assert result[:6] == (result_id, 'integer', WORKER, sid, 'completed', 'Private return')
    assert not f.accepted[0]
    for snapshot, state, status in ((f.accepted, 'callback_accepted', 'in_progress'),
                                    (before, 'callback_accepted', 'in_progress'),
                                    (after, 'callback_consumed', 'completed')):
        reports, results, ledger, binding = snapshot
        assert results == [result]
        assert ledger == [(WORKER, f.origin, sid, sid, result_id, 'integer', state)]
        assert binding == (WORKER, sid, status)
    # One ordinary report is already durable. The transaction must preserve
    # its exact row and append exactly one more with the completed transition.
    assert len(after[0]) - len(before[0]) == 1
    prior, = before[0]
    preserved, appended = after[0]
    assert prior == preserved and prior[0] < appended[0]
    for audit in after[0]:
        assert type(audit[0]) is int and audit[1:4] == (child, WORKER, 'completion_report')
        assert json.loads(audit[4]) == expected
    print('A7 checked ordinary/consumption', f.mode, len(before[0]), len(after[0]) - len(before[0]), flush=True)


def _reader(f: Any) -> sqlite3.Connection:
    return sqlite3.connect(f.db_path.as_uri() + '?mode=ro', uri=True, timeout=0)


def _stage_storage(path: Path) -> None:
    """Direct WAL observations of legacy install and plain writers, before org startup."""
    from runtime.infrastructure.database import Database

    action = 'authority_policy_v2_result_stage'
    insert = 'INSERT INTO audit_log(id,task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?,?)'
    old = [(i, 'foreign', 'peer', action if i != 9 else 'unrelated', raw, 'old')
           for i, raw in ((2, '{"result_id":7}'), (9, None), (17, b'{"result_id":4,"result_id":7}'),
                          (23, b'{"result_id":9}'))]
    proofs = 'SELECT id,state FROM ordinary_stage_proof ORDER BY id'

    def rows(c: sqlite3.Connection, sql: str) -> list[tuple]:
        with closing(c.execute(sql)) as cursor:
            return list(map(tuple, cursor))

    def snapshot(c: sqlite3.Connection) -> tuple:
        return (rows(c, 'SELECT * FROM sqlite_schema ORDER BY rowid'),
                rows(c, 'SELECT * FROM audit_log ORDER BY id'), rows(c, 'SELECT * FROM sqlite_sequence'))

    def rejected(c: sqlite3.Connection, sql: str, args: tuple = ()) -> None:
        try:
            c.execute(sql, args).close()
        except sqlite3.DatabaseError:
            return
        raise AssertionError(('accepted forbidden maintenance', sql))

    with closing(Database(path)) as db, closing(sqlite3.connect(path)) as peer:
        assert not rows(peer, "SELECT name FROM sqlite_schema WHERE name GLOB 'ordinary_stage_*'")
        with peer:
            peer.executemany(insert, old).close()
        before = snapshot(peer)
        assert hasattr(db, 'install_stage_lookup'), 'no org installer for existing stage audits'
        from runtime.infrastructure.db import stage_lookup
        with db.workflow_schema_transaction() as conn:
            try:
                db.install_stage_lookup()
            except ValueError:
                assert conn.in_transaction and snapshot(conn) == before
            else:
                raise AssertionError('committed caller transaction')

        project = stage_lookup.promote
        for fault in ('after-ddl', 'midway', 'skip-middle', 'before-commit'):
            seen = []

            def interrupted(c: sqlite3.Connection, key: int) -> None:
                seen.append(key)
                assert snapshot(peer) == before
                if fault == 'skip-middle' and key == 17:
                    return
                if fault == 'after-ddl' or fault == 'midway' and key == 17:
                    raise sqlite3.OperationalError('private interruption')
                project(c, key)

            def stop_commit(op: int, arg: str, *rest: object) -> int:
                return (sqlite3.SQLITE_DENY if op == sqlite3.SQLITE_TRANSACTION and arg == 'COMMIT'
                        and fault == 'before-commit' else sqlite3.SQLITE_OK)

            with db._lock, patch.object(stage_lookup, 'promote', interrupted):
                db._conn.set_authorizer(stop_commit)
                try:
                    db.install_stage_lookup()
                except sqlite3.DatabaseError:
                    assert not db.in_transaction
                else:
                    raise AssertionError(('partial coverage committed', fault))
                finally:
                    db._conn.set_authorizer(None)
            assert seen == {'after-ddl': [2], 'midway': [2, 17]}.get(fault, [2, 17, 23])
            with closing(sqlite3.connect(path)) as independent:
                assert snapshot(independent) == snapshot(peer) == before
            print('INSTALL rollback', fault, seen, flush=True)
        # One writer owns the entire build. Before it starts, even schema
        # inspection must wait behind a writer, and during it no peer may slip in.
        with db._lock:
            timeout = db._conn.execute('PRAGMA busy_timeout').fetchone()[0]
            db._conn.execute('PRAGMA busy_timeout=0').close()
            peer.execute('BEGIN IMMEDIATE').close()
            peer.execute("UPDATE audit_log SET timestamp='committed-first' WHERE id=17").close()
            try:
                db.install_stage_lookup()
            except sqlite3.OperationalError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
            else:
                raise AssertionError('installed across a competing writer')
            finally:
                db._conn.execute(f'PRAGMA busy_timeout={timeout}').close()
                peer.commit()
        before = snapshot(peer)
        peer.execute('PRAGMA busy_timeout=0').close()
        locked = []

        def contend(c: sqlite3.Connection, key: int) -> None:
            assert c.in_transaction and db._lock._is_owned()
            try:
                peer.execute('BEGIN IMMEDIATE').close()
            except sqlite3.OperationalError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
                locked.append(key)
            else:
                raise AssertionError('backfill gap')
            project(c, key)

        with patch.object(stage_lookup, 'promote', contend):
            db.install_stage_lookup()
        assert locked == [2, 17, 23]
        installed = snapshot(peer)
        assert installed[1:] == before[1:] and rows(peer, proofs) == [(2, 0), (17, 1), (23, 0)]
        with patch.object(stage_lookup, 'promote', side_effect=AssertionError('replayed old history')):
            db.install_stage_lookup()
        assert snapshot(peer) == installed
        stale = rows(peer, 'SELECT certified,invalid,result_key,attempt_key,binding_key,sid,task_cell,'
                     'task_json,agent_cell,agent_json FROM ordinary_stage_proof WHERE id=2')[0]
        with peer:
            peer.execute("UPDATE audit_log SET payload=? WHERE id=2", ('{"result_id":8}',)).close()
        assert rows(peer, proofs) == [(2, 2), (17, 1), (23, 0)]
        update = ('UPDATE ordinary_stage_proof SET certified=raw,invalid=?,result_key=?,attempt_key=?,'
                  'binding_key=?,sid=?,task_cell=?,task_json=?,agent_cell=?,agent_json=? WHERE id=2')
        for c in (peer, db._conn):
            with db._lock, c:
                rejected(c, 'UPDATE ordinary_stage_proof SET raw=certified WHERE id=2')
                rejected(c, update, stale[1:])
                rejected(c, 'DELETE FROM ordinary_stage_proof WHERE id=2')
                rejected(c, 'REPLACE INTO ordinary_stage_proof(id) VALUES (2)')
                rejected(c, 'UPDATE OR REPLACE ordinary_stage_proof SET id=23 WHERE id=2')
                assert rows(c, proofs)[0] == (2, 2)
        for statement, expected in (
            ("REPLACE INTO audit_log SELECT id,task_id,agent,action,payload,timestamp FROM audit_log WHERE id=23",
             [(2, 2), (17, 1), (23, 2)]),
            ("REPLACE INTO audit_log VALUES(23,'t','m','other',NULL,'now')", [(2, 2), (17, 1)]),
            (f"REPLACE INTO audit_log VALUES(9,'t','m','{action}',NULL,'now')",
             [(2, 2), (9, 2), (17, 1), (23, 0)]),
            ('UPDATE OR REPLACE audit_log SET id=23 WHERE id=17', [(2, 2), (23, 2)]),
            ('UPDATE OR REPLACE audit_log SET id=23 WHERE id=9', [(2, 2), (17, 1)]),
            ('UPDATE audit_log SET id=41 WHERE id=17', [(2, 2), (23, 0), (41, 2)]),
        ):
            baseline = rows(peer, proofs)
            peer.execute(statement).close()
            assert rows(peer, proofs) == expected
            with closing(sqlite3.connect(path)) as check:
                assert rows(check, proofs) == baseline
            peer.rollback()
            assert rows(peer, proofs) == baseline
            with peer:
                peer.execute(statement).close()
            with closing(sqlite3.connect(path)) as check:
                assert rows(check, proofs) == expected
            with peer:
                peer.execute('DELETE FROM audit_log').close()
                peer.executemany(insert, old).close()
                peer.execute("UPDATE audit_log SET payload=? WHERE id=2", ('{"result_id":8}',)).close()
            with db.workflow_schema_transaction() as conn:
                for key in (17, 23):
                    project(conn, key)
            assert rows(peer, proofs) == baseline
        print('INSTALL fresh/old, stale promotion, replacement and rollback', flush=True)
        # Native helpers retain different transaction owners. Cut the raw
        # insert, the projection and standalone commit independently.
        with peer:
            peer.execute('DELETE FROM audit_log').close()
        payload = {'result_id': 37, 'a': '非ASCII'}
        native = ('t', 'm', action, payload)
        for canonical in (False, True):
            with db.workflow_schema_transaction() as conn:
                conn.execute("INSERT INTO audit_log VALUES (1,'t','m','other',NULL,'s')").close()
                conn.execute('SAVEPOINT caller').close()
                ident = db.insert_audit_log_uncommitted(*native, canonical_payload=canonical)
                text = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False) if canonical else json.dumps(payload)
                assert rows(conn, 'SELECT id,payload FROM audit_log ORDER BY id') == [(1, None), (ident, text)]
                assert rows(conn, proofs) == [(ident, 0)]
                assert not rows(peer, proofs) and not rows(peer, 'SELECT * FROM audit_log')
                conn.execute('ROLLBACK TO caller').close()
                assert rows(conn, 'SELECT id FROM audit_log') == [(1,)] and not rows(conn, proofs)
                conn.execute('DELETE FROM audit_log').close()
        for inline in (False, True):
            method = db.insert_audit_log if inline else db.insert_audit_log_uncommitted
            for cut in ('projection', 'ignored', 'skipped', 'commit' if inline else 'outer'):
                def stop_write(op: int, arg: str, *rest: object) -> int:
                    return (sqlite3.SQLITE_DENY if op == sqlite3.SQLITE_TRANSACTION and arg == 'COMMIT'
                            and cut == 'commit' else sqlite3.SQLITE_OK)

                with db._lock, ExitStack() as stack:
                    c = db._conn
                    if cut == 'skipped':
                        stack.enter_context(patch.object(stage_lookup, 'promote', return_value=None))
                    if cut == 'projection':
                        stack.enter_context(patch.object(stage_lookup, 'promote',
                            side_effect=sqlite3.OperationalError('private projection failure')))
                    if cut == 'ignored':
                        c.execute('CREATE TEMP TRIGGER skip_key BEFORE INSERT ON main.ordinary_stage_proof '
                                  'BEGIN SELECT RAISE(IGNORE); END').close()
                    c.set_authorizer(stop_write)
                    try:
                        method(*native)
                        assert cut == 'outer' and db.in_transaction and rows(c, proofs), (
                            'unexpected native success', cut, inline, rows(c, proofs))
                    except sqlite3.DatabaseError:
                        assert cut != 'outer' and not rows(c, proofs) and not rows(c, 'SELECT * FROM audit_log')
                    finally:
                        c.set_authorizer(None)
                        c.rollback()
                        if cut == 'ignored':
                            c.execute('DROP TRIGGER temp.skip_key').close()
                    assert not rows(peer, proofs) and not rows(peer, 'SELECT * FROM audit_log')
                print('WRITER rollback', inline, cut, flush=True)
        key = db.insert_audit_log(*native)
        empty = db.insert_audit_log('t', 'm', action, {})
        assert rows(peer, proofs) == [(key, 0), (empty, 1)]
        assert rows(peer, 'SELECT id,payload FROM audit_log ORDER BY id') == [(key, json.dumps(payload)), (empty, None)]
        with peer:
            peer.execute('CREATE TEMP TRIGGER skip_dirty BEFORE UPDATE OF raw ON main.ordinary_stage_proof '
                         'BEGIN SELECT RAISE(IGNORE); END').close()
            rejected(peer, 'UPDATE OR IGNORE audit_log SET payload=NULL WHERE id=?', (key,))
            assert rows(peer, proofs) == [(key, 0), (empty, 1)]
            assert rows(peer, 'SELECT id,payload FROM audit_log ORDER BY id')[0] == (key, json.dumps(payload))
        with closing(Database(path)) as other:
            final = other.insert_audit_log(*native)
            assert rows(peer, proofs)[-1] == (final, 0) and final > empty
        print('WRITER distinct handles, standalone, canonical and caller rollback', flush=True)



def _stage_volume(f: Any) -> None:
    """Commit the representative volume before the unassisted worker take."""
    from runtime.models import authority_policy_v2_attempt_id

    dense = f.scenario.startswith('dense-')
    early = dense and f.entries[-1][0] == 'delegate'
    _, parent, sid, result_id = f.entries[-1 if early else -2]
    assert (parent, sid) == (f.parent, f.previous)
    binding = f.db.get_authority_policy_v2_session_binding(
        root_task_id=parent, manager_agent=MANAGER, manager_session_id=sid)
    assert binding and binding.team == 'engineering'
    attempt = authority_policy_v2_attempt_id(manager_agent=MANAGER, manager_session_id=sid,
        result_id=result_id, root_task_id=parent, team=binding.team)
    action = 'authority_policy_v2_result_stage'
    # Synthetic unrelated records confined to this private database.
    # Their content has no authority. The real result and binding stay intact.
    insert = "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)"
    totals = ('SELECT count(*),coalesce(sum(length(CAST(payload AS BLOB))),0),'
              'coalesce(max(length(CAST(payload AS BLOB))),0) FROM audit_log WHERE action=?')
    now = datetime.now(timezone.utc).isoformat()

    def foreign(index: int, size: int, damage: str) -> tuple:
        payload = dict(stage='admitted', attempt_id=f'attempt-{index}', result_id=1000000 + index,
            binding_id=f'binding-{index}', contract_id='synthetic', contract_version='v1',
            contract_digest='a' * 64, release_id='foreign', activation_id='activation', activation_epoch=1,
            selector_id='selector', assessment_digest='b' * 64, owner_attempt_id=f'owner-{index}',
            origin_boot_id='boot', finalization_state='unfinalized')
        scope, actor = f'foreign-{index}', 'other'
        if dense:
            payload.update(manager_session_id=sid, manager_agent=MANAGER, root_task_id=f'other-{index}')
            actor = MANAGER
        if damage in ('last-hit', 'last-miss'):
            payload.update(root_task_id=parent if damage == 'last-hit' else 'elsewhere', manager_agent='foreign')
        elif damage == 'conflict':
            payload['result_id'] = result_id
        elif damage == 'attempt':
            payload['attempt_id'] = attempt
        elif damage == 'binding':
            payload['binding_id'] = binding.binding_id
        elif damage in ('identity', 'both-columns', 'task-column', 'agent-column', 'other-session'):
            payload['manager_session_id'] = sid if damage != 'other-session' else sid + '-other'
            if damage in ('both-columns', 'task-column', 'other-session'):
                scope = parent
            else:
                payload['root_task_id'] = parent
            if damage in ('both-columns', 'agent-column', 'other-session'):
                actor = MANAGER
            else:
                payload['manager_agent'] = MANAGER
        elif damage in ('X', 'Y', 'X-sid', 'Y-sid', 'X-task', 'Y-agent'):
            payload.update(manager_session_id=sid + ('!' if damage.endswith('sid') else ''),
                           root_task_id='other' if damage.startswith('X') else parent,
                           manager_agent=MANAGER if damage.startswith('X') else 'other')
            if damage.startswith('X') and damage != 'X-task':
                scope = parent
            if damage.startswith('Y') and damage != 'Y-agent':
                actor = MANAGER
        elif damage == 'wide':
            payload['result_id'] = result_id + 2 ** 64
        elif damage == 'decimal':
            payload['result_id'] = str(result_id + 2 ** 64)
        elif damage == 'null':
            payload['result_id'] = None
        elif damage == 'missing':
            del payload['result_id']
        elif damage in ('optional', 'columns-only'):
            payload.update(attempt_id=None, binding_id=[], manager_agent=13, root_task_id={},
                           manager_session_id=sid)
            if damage == 'columns-only':
                scope, actor = parent, MANAGER
        elif damage == 'boolean':
            payload['result_id'] = True
        elif damage == 'float':
            payload['result_id'] = 1.0
        elif damage == 'nested':
            payload['extra'] = [{'text': 'valid'}]
        elif damage == 'order':
            payload = dict(reversed(payload.items()))
        prefix = {
            'duplicate': '{"result_id":0,',
            'same': '{"stage":"admitted",',
            'escaped': r'{"st\u0061ge":"admitted",',
            'nested-duplicate': '{"extra":{"k":1,"k":2},',
            'constant': '{"extra":NaN,',
            'malformed': '{"extra":,',
        }.get(damage, '{')
        text = prefix + json.dumps(payload)[1:]
        if damage == 'root':
            text = '[]'
        elif damage == 'bom':
            text = '\ufeff' + text
        elif damage == 'utf8':
            text = b'\xff'
        if isinstance(text, str):
            missing = size - len(text.encode())
            assert missing >= 0
            if damage == 'root':
                text += ' ' * missing
            else:
                padding = ('release_id', 'activation_id', 'selector_id', 'origin_boot_id', 'owner_attempt_id')
                for offset, key in enumerate(padding):
                    payload[key] += 'x' * (missing // len(padding) + int(offset < missing % len(padding)))
                text = ('\ufeff' if damage == 'bom' else '') + prefix + json.dumps(payload)[1:]
            assert len(text.encode()) == size
        else:
            text = text.ljust(size)
        return (scope, actor, action, text, now)

    with f.db._lock:
        assert not f.conn.in_transaction
        original = tuple(f.conn.execute(totals, (action,)).fetchone())
        added, added_bytes = 6869 - original[0], 6309334 - original[1]
        width, extra = divmod(added_bytes - 1024, added - 1)
        target = int(f.scenario.split('-')[1]) if dense else 7269 if f.scenario in ('growth', 'combined') else 6869
        with f.conn:
            reserve_last = dense and f.scenario.endswith(('-select', '-stop', '-miss'))
            for last in range(target - original[0] - int(reserve_last)):
                size = (1024 if last == added - 1 else width + int(last < extra)) if last < added else 918
                scope, actor, _, raw, _ = foreign(last, size, '')
                f.last = f.db.insert_audit_log_uncommitted(scope, actor, action, json.loads(raw))
                if last == added - 1:
                    assert tuple(f.conn.execute(totals, (action,)).fetchone()) == (6869, 6309334, 1024)
        assert not f.conn.in_transaction
        now = f.conn.execute('SELECT timestamp FROM audit_log WHERE id=?', (f.last,)).fetchone()[0]
        f.volumes = totals, (action,)
        f.volume = (target, 6309334 + (target - 6869) * 918, 1024)
        f.summary = 'w' * 65536 if dense or f.scenario in ('large', 'combined') else 'Private return'
        if reserve_last:
            f.last_pair = tuple(foreign(last + 1, 918, name) for name in ('last-hit', 'last-miss'))
            assert tuple(f.conn.execute(*f.volumes).fetchone()) == (target - 1, f.volume[1] - 918, 1024)
            return
        if dense:
            with closing(_reader(f)) as reader:
                assert reader.execute(*f.volumes).fetchone() == f.volume
                assert reader.execute('SELECT count(*) FROM ordinary_stage_proof WHERE state=0').fetchone() == (target,)
            print('DENSE committed', f.mode, f.volume, 'old', original, 'before child', early, flush=True)
            return
        with closing(_reader(f)) as reader:
            assert reader.execute(*f.volumes).fetchone() == f.volume
            assert reader.execute('SELECT output_summary FROM task_results WHERE task_id=?',
                                  (f.children[0],)).fetchall() == [(f.summary,)]
        print('VOLUME durable', f.volume, 'child summary', len(f.summary), flush=True)
        if f.scenario == 'combined':
            f.suffix = [foreign(last + n, 918, '') for n in range(1, 1325)]
        f.oracle = dict(task_id=parent, agent=MANAGER, result_id=result_id)
        f.derived_attempt = attempt
        f.samples = {name: foreign(last, size, name) for name in (
            'clean', 'conflict', 'attempt', 'binding', 'identity', 'both-columns', 'task-column', 'agent-column',
            'duplicate', 'same', 'escaped', 'nested-duplicate', 'malformed', 'boolean', 'float',
            'constant', 'root', 'bom', 'utf8', 'other-session', 'nested', 'order', 'exhaust',
            'X', 'Y', 'X-sid', 'Y-sid', 'X-task', 'Y-agent', 'wide', 'decimal', 'null', 'missing',
            'optional', 'columns-only')}
        with closing(f.conn.execute(
                "EXPLAIN QUERY PLAN SELECT id,typeof(payload),length(CAST(payload AS BLOB)) "
                "FROM audit_log INDEXED BY idx_audit_log_action "
                "WHERE action='authority_policy_v2_result_stage' ORDER BY id")) as cursor:
            plan = [row[3] for row in cursor]
        assert any('SEARCH audit_log USING INDEX idx_audit_log_action' in line for line in plan), plan
        print('VOLUME plan', plan, flush=True)
        print('VOLUME prefix', original, 'added', added, 'count/bytes/max', (6869, 6309334, 1024), flush=True)


def _persistent_volume(reader: sqlite3.Connection, f: Any, point: str) -> None:
    count = int(f.scenario.split('-')[1])
    actual = reader.execute("SELECT count(*),sum(length(CAST(payload AS BLOB))),max(length(CAST(payload AS BLOB))) "
                            "FROM audit_log WHERE action='authority_policy_v2_result_stage'").fetchone()
    assert tuple(actual) == (count, {7417: 6812398, 8593: 7891966}[count], 1024)
    assert reader.execute('SELECT count(*) FROM ordinary_stage_proof WHERE state=0').fetchone()[0] == count
    assert reader.execute('SELECT output_summary FROM task_results WHERE task_id=?', (f.children[0],)).fetchone()[0] == 'w' * 65536
    results = reader.execute('SELECT count(*) FROM task_results').fetchone()[0]
    assert results == (8 if point in ('before POST', 'loss') or f.veto else 9), (point, results)
    assert f.step == 3
    print('DENSE', f.mode, point, tuple(actual), 'summary', 65536, 'results', results, flush=True)


def _volume_samples(f: Any, owner: Any = None, entry: Any = None, manager: Any = None) -> None:
    """Compare the actual selection and final fences to a separate native read."""
    from runtime.orchestrator.task_pause import DeferredRootPause
    stage = 'writer' if owner is not None else 'selection'
    task = f.db.get_task(f.parent)
    if owner is None:
        # The savepoint below is fixture-owned. Resolve the real roster before
        # taking that lock. The unassisted take uses its own ordinary lookup.
        from runtime.orchestrator.prompt_loader import load_agent_with_revision
        manager = load_agent_with_revision(f.org.orchestrator._paths, task.assigned_agent)
        assert manager is not None
    before = _watermark(f)
    attempts = _attempts(f)
    # These mutations affect only the private transaction. In particular, a
    # perfectly matching report and step must never stand in for the child.
    child = f.children[0]
    for name, key, update, cause in (
        ('parent-note', f.parent, "note='Delegated to s3_author (child=wrong)'", 'ordinary_child_owner'),
        ('child-brief', child, "brief=brief||'changed'", 'ordinary_child_ambiguous'),
        ('child-summary', child, "output_summary='changed'", 'ordinary_report_body'),
        ('child-team', child, "team='wrong'", 'ordinary_child_ambiguous'),
        ('child-assignment', child, "assigned_agent='s3_alt'", 'ordinary_child_ambiguous'),
        ('child-timeout', child, 'session_timeout_seconds=coalesce(session_timeout_seconds,0)+1',
         'ordinary_child_ambiguous'),
        ('child-retry', child, "revisit_of_task_id=id", 'ordinary_child_ambiguous'),
        # Keep the parent preparation fingerprint intact to reach the
        # dependency proof inside the writer on both corrupt wait lists.
        ('child-missing-job', child, "blocked_on_job_ids='[\"JOB-missing\"]'", 'ordinary_wait_missing'),
        ('child-invalid-jobs', child, "blocked_on_job_ids='{}'", 'ordinary_wait_invalid'),
    ):
        with f.db._lock:
            assert f.conn.in_transaction == (owner is not None)
            target = 'task_results' if name == 'child-summary' else 'tasks'
            column = 'task_id' if name == 'child-summary' else 'id'
            read = f'SELECT * FROM {target} WHERE {column}=?'
            original = tuple(f.conn.execute(read, (key,)).fetchone())
            f.conn.execute('SAVEPOINT dispatch_damage').close()
            try:
                with closing(f.conn.execute(f'UPDATE {target} SET {update} WHERE {column}=?', (key,))) as cur:
                    assert cur.rowcount == 1
                changed = f.conn.execute(read, (key,)).fetchone()
                assert tuple(changed) != original, ('unchanged dispatch input', stage, name)
                if name == 'child-timeout':
                    prior = original[changed.keys().index('session_timeout_seconds')]
                    assert changed['session_timeout_seconds'] == (prior or 0) + 1
                    print('TIMEOUT', stage, prior, '->', changed['session_timeout_seconds'], flush=True)
                f.sample = stage, name
                reached = len(f.probes)
                if owner is None:
                    assert not eligible(f.org.orchestrator, task, manager=manager)
                else:
                    try:
                        f.business(owner, entry, manager)
                    except DeferredRootPause:
                        pass
                    else:
                        raise AssertionError(('unexpected changed dispatch admission', name))
                assert f.probes[reached:] == [(0, 0, cause)], (name, f.probes[reached:])
                print('REFUSED before stage scan', stage, name, cause, flush=True)
            finally:
                f.sample = None
                f.conn.execute('ROLLBACK TO dispatch_damage').close()
                f.conn.execute('RELEASE dispatch_damage').close()
            assert tuple(f.conn.execute(read, (key,)).fetchone()) == original
            assert f.conn.in_transaction == (owner is not None)
        assert _watermark(f) == before and _attempts(f) == attempts
    if f.scenario == 'combined':
        _physical_attempts(f, task, manager, owner, entry, stage)
    routes = [('dirty', name) for name in f.samples]
    routes.extend(('projected', name) for name in f.samples if name not in
                  ('duplicate', 'same', 'escaped', 'nested-duplicate', 'malformed', 'constant',
                   'root', 'bom', 'utf8', 'exhaust'))
    for route, case in routes:
        scope, actor, action, raw, stamp = f.samples[case]
        with f.db._lock:
            assert f.conn.in_transaction == (owner is not None)
            f.conn.execute('SAVEPOINT last_stage').close()
            try:
                if route == 'dirty':
                    f.conn.execute('UPDATE audit_log SET task_id=?,agent=?,payload=? WHERE id=?',
                                   (scope, actor, raw, f.last)).close()
                else:
                    f.conn.execute('DELETE FROM audit_log WHERE id=?', (f.last,)).close()
                    inserted = f.db.insert_audit_log_uncommitted(scope, actor, action, json.loads(raw))
                    assert inserted > f.last and not f.conn.execute(
                        'SELECT 1 FROM ordinary_stage_proof WHERE state=2').fetchone()
                assert tuple(f.conn.execute(*f.volumes).fetchone()) == f.volume
                if case == 'exhaust':
                    f.conn.execute('UPDATE audit_log SET payload=payload WHERE action=?', (action,)).close()
                    assert f.conn.execute('SELECT count(*) FROM ordinary_stage_proof WHERE state=2').fetchone()[0] == f.volume[0]
                    f.conn.executemany('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) '
                        'VALUES (?,?,?,?,?)', f.suffix if f.scenario == 'combined' else
                        [(scope, actor, action, raw, stamp)] * 1324).close()
                native = authenticated_omitted_result(f.db, **f.oracle)
                assert (native is not None) == (case in ('clean', 'other-session', 'nested', 'order', 'exhaust',
                                                         'X-sid', 'Y-sid', 'X-task', 'Y-agent', 'wide', 'optional'))
                f.sample = stage, route + '-' + case
                reached = len(f.probes)
                if owner is not None and (native is None or case == 'exhaust'):
                    # This is the real prepared invocation, after the healthy
                    # first read. Never pass a damaged result to the claim.
                    try:
                        f.business(owner, entry, manager)
                    except DeferredRootPause:
                        allowed = False
                    else:
                        raise AssertionError(('unexpected writer admission', case))
                else:
                    allowed = eligible(f.org.orchestrator, task, manager=manager, invocation=owner)
                assert len(f.probes) == reached + 1, ('wrong guard', stage, case)
                count, size, cause = f.probes[-1]
                if case == 'exhaust':
                    assert not allowed and cause in ('rows', 'work', 'bytes'), (count, cause)
                    assert f.volume[0] <= count < 8193
                    if f.scenario == 'combined':
                        # Pin the adjacent clean records on this exact ledger.
                        # Only the independent 7,269-stage corpus is durable.
                        assert cause == 'rows'
                        for n in (count + 1, count):
                            f.conn.execute('DELETE FROM audit_log WHERE action=? AND id IN '
                                '(SELECT id FROM audit_log WHERE action=? ORDER BY id LIMIT -1 OFFSET ?)',
                                (action, action, n)).close()
                            assert f.conn.execute(*f.volumes).fetchone()[0] == n
                            assert authenticated_omitted_result(f.db, **f.oracle) is not None
                            writes = f.conn.total_changes
                            f.sample = stage, 'boundary-' + str(n)
                            assert eligible(f.org.orchestrator, task, manager=manager, invocation=owner) == (n == count)
                            assert f.probes[-1] == (count, size, None if n == count else 'rows')
                            assert writes == f.conn.total_changes and attempts == _attempts(f)
                        print('ADJACENT', stage, 'accepted', count, 'refused', count + 1, cause, flush=True)
                else:
                    expected_raw = (1, len(raw if isinstance(raw, bytes) else raw.encode())) if route == 'dirty' else (0, 0)
                    assert (count, size) == expected_raw, (stage, route, case, f.probes[-1])
                    assert allowed == (native is not None) and cause not in ('rows', 'work', 'bytes', 'deadline', 'sql')
                    if case in ('conflict', 'attempt', 'binding', 'identity', 'both-columns',
                                'task-column', 'agent-column', 'boolean', 'float', 'X', 'Y', 'columns-only'):
                        assert cause == 'ordinary_stage_conflict'
                    if case in ('duplicate', 'same'):
                        assert cause == 'ordinary_stage_duplicate'
                    if native is not None:
                        assert cause is None
                print('DIFFERENTIAL', stage, route, case, 'native', native is not None, 'admitted', allowed, flush=True)
            finally:
                f.sample = None
                f.conn.execute('ROLLBACK TO last_stage').close()
                f.conn.execute('RELEASE last_stage').close()
            assert tuple(f.conn.execute('SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE id=?',
                                        (f.last,)).fetchone()) == f.samples['clean']
            assert f.conn.in_transaction == (owner is not None)
    assert _watermark(f) == before and _attempts(f) == attempts
    f.sized.append(stage)


def _physical_attempts(f: Any, task: Any, manager: Any, owner: Any, entry: Any, stage: str) -> None:
    """A corrupt unaudited attempt is still physical evidence, independently of all stages."""
    from runtime.infrastructure.db import stage_lookup
    from runtime.orchestrator.task_pause import DeferredRootPause
    from runtime.workflows.sequential_history import _sql_budgets

    def probe(veto: bool) -> None:
        if owner is None or not veto:
            assert eligible(f.org.orchestrator, task, manager=manager, invocation=owner) != veto
        else:
            try:
                f.business(owner, entry, manager)
            except DeferredRootPause:
                return
            raise AssertionError('fresh writer ignored physical veto')

    with f.db._lock:
        alternate, = f.conn.execute('SELECT id FROM task_results WHERE task_id=?', (f.children[0],)).fetchone()
        assert alternate != f.oracle['result_id']
        for arm in ('result', 'attempt', 'identity', 'miss'):
            rid = f.oracle['result_id'] if arm == 'result' else alternate
            key = f.derived_attempt if arm == 'attempt' else 'foreign-attempt'
            triple = (f.parent, MANAGER, f.previous) if arm == 'identity' else ('foreign', 'peer', 'other')
            f.conn.execute('SAVEPOINT physical').close()
            try:
                f.conn.execute("""INSERT INTO authority_policy_v2_attempts
                    (attempt_id,team,root_task_id,manager_agent,manager_session_id,result_id,binding_id,
                     contract_id,contract_version,contract_digest,release_id,activation_id,activation_epoch,
                     selector_id,stage,finalization_state,origin_boot_id,owner_attempt_id,assessment_digest,
                     canonical_payload_json,created_at)
                    VALUES (?,'engineering',?,?,?,?,'other','contract','v1','digest','release','activation',1,
                            'selector','admitted','unfinalized','boot','owner','digest','{','now')""",
                    (key, *triple, rid)).close()
                assert tuple(f.conn.execute('SELECT result_id,canonical_payload_json FROM authority_policy_v2_attempts '
                                            'WHERE attempt_id=?', (key,)).fetchone()) == (rid, '{')
                assert f.db.get_authority_policy_v2_attempt_for_result(rid) is None
                assert (authenticated_omitted_result(f.db, **f.oracle) is None) == (arm != 'miss')
                reached = len(f.stage_reads)
                f.sample = stage, 'physical-' + arm
                probe(arm != 'miss')
                expected = None if arm == 'miss' else 'ordinary_competing_owner'
                assert f.probes[-1] == (0, 0, expected), (arm, f.probes[-1])
                assert len(f.stage_reads) == reached + int(arm == 'miss')
                print('PHYSICAL attempt', stage, arm, expected, flush=True)
            finally:
                f.sample = None
                f.conn.execute('ROLLBACK TO physical').close()
                f.conn.execute('RELEASE physical').close()

        # Spend the real remaining VM allowance inside a seek. Leave every
        # other limit and the progress hook unchanged. Restore the outer
        # meter and require a fresh successful read on the original rows.
        interrupted = []
        original = stage_lookup.probes

        def expensive(*args: Any):
            for sql, values in original(*args):
                yield sql, values
                conn, meter = _sql_budgets.get()[-1]
                assert conn is f.conn and meter.sql_limit == 2000000
                interrupted.append(meter)
                with closing(conn.cursor()) as cursor:
                    cursor.execute('WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n '
                                   'WHERE x<200000) SELECT sum(x) FROM n').fetchone()
                raise AssertionError('SQLite failed to interrupt')

        f.sample = stage, 'sql-interrupt'
        outer = _ReadBudget()
        with _sql_budget(f.conn, outer), patch.object(stage_lookup, 'probes', expensive):
            probe(True)
            meter, = interrupted
            assert meter._sql_exhaustion.dimension == 'sql' and meter.sql_steps == 2001000
            assert f.probes[-1] == (0, 0, 'OperationalError')
            initial = outer.sql_steps
            with closing(f.conn.execute('SELECT count(*) FROM ordinary_stage_proof WHERE id+0>0')) as cursor:
                assert cursor.fetchone()[0] == f.volume[0]
            assert outer.sql_steps > initial and meter.sql_steps == 2001000
        assert f.conn.in_transaction == (owner is not None)
        f.sample = stage, 'sql-restored'
        probe(False)
        assert f.probes[-1] == (0, 0, None)
        f.sample = None
        print('PHYSICAL interrupted', stage, meter.sql_steps, 'outer restored', outer.sql_steps, flush=True)


def _physical_seed(path: Path, checkpoint: Path, scenario: str) -> Any:
    """Start from the drained loser. For an upgrade the loser ran the pre-extension release."""
    from runtime.infrastructure.database import Database
    from runtime.models import authority_policy_v2_attempt_id

    parent, step, sid, _, inode, _ = json.loads(checkpoint.read_text())
    assert step == 3 and path.stat().st_ino == inode
    action = 'authority_policy_v2_result_stage'
    with closing(Database(path)) as db, closing(sqlite3.connect(path)) as peer:
        peer.row_factory = sqlite3.Row
        result, = peer.execute('SELECT * FROM task_results WHERE task_id=? AND session_id=?', (parent, sid))
        key = result['id']
        oracle = dict(task_id=parent, agent=MANAGER, result_id=key)
        assert authenticated_omitted_result(db, **oracle) == dict(result)
        binding = db.get_authority_policy_v2_session_binding(
            root_task_id=parent, manager_agent=MANAGER, manager_session_id=sid)
        assert binding and binding.team == 'engineering'
        attempt = authority_policy_v2_attempt_id(root_task_id=parent, manager_agent=MANAGER,
            manager_session_id=sid, team=binding.team, result_id=key)

        def row(task: str = 'foreign', agent: str = 'peer', raw: str | bytes | None = None, **fields: Any) -> tuple:
            payload = dict(result_id=key + 1, attempt_id='elsewhere', binding_id='unrelated')
            payload.update(fields)
            return task, agent, action, json.dumps(payload) if raw is None else raw

        x = dict(root_task_id='foreign', manager_agent=MANAGER)
        y = dict(root_task_id=parent, manager_agent='peer')
        optional = dict(root_task_id={}, manager_agent=13, attempt_id=None, binding_id=[])
        # Pinned independently of either reader. Numbers are the first conflicting
        # index in the real disjunction, including its leading invalid-row probe.
        good = dict(clean=row(), wide=row(result_id=key + 2**64),
            other=row(parent, MANAGER, manager_session_id=sid + '!'),
            x_sid=row(parent, manager_session_id=sid + '!', **x),
            y_sid=row(agent=MANAGER, manager_session_id=sid + '!', **y),
            x_task=row(manager_session_id=sid, **x), y_agent=row(manager_session_id=sid, **y),
            optional=row(manager_session_id=sid, **optional), absent=row(raw='{"result_id":-2}'),
            nested=row(extra=[{'text': 'valid'}]), order=row(raw='{"extra": 2, "result_id": -7}'),
            blob=row(raw=b'{"result_id":-1}'))
        bad = {
            'result': (2, row(result_id=key)), 'attempt': (3, row(attempt_id=attempt)),
            'binding': (4, row(binding_id=binding.binding_id)),
            'columns': (5, row(parent, MANAGER, manager_session_id=sid, root_task_id='other', manager_agent='peer')),
            'Y': (6, row(agent=MANAGER, manager_session_id=sid, **y)),
            'X': (7, row(parent, manager_session_id=sid, **x)),
            'json': (8, row(manager_session_id=sid, root_task_id=parent, manager_agent=MANAGER)),
            'nonstring': (5, row(parent, MANAGER, manager_session_id=sid, **optional)),
            'blob-hit': (2, row(raw=json.dumps({'result_id': key}).encode())),
            'decimal': (1, row(result_id=str(key + 2**64))), 'null': (1, row(result_id=None)),
            'boolean': (1, row(result_id=True)), 'float': (1, row(result_id=1.0)),
            'missing': (1, row(raw='{"other": 1}')),
        }
        raw_only = dict(duplicate='{"result_id":0,"result_id":1}', same='{"result_id":1,"result_id":1}',
            escaped=r'{"st\u0061ge":1,"stage":1,"result_id":-1}',
            nested='{"extra":{"k":1,"k":2},"result_id":-1}', constant='{"result_id":NaN}',
            malformed='{"result_id":,}', root='[]', bom='\ufeff{"result_id":-1}', utf8=b'\xff')
        bad.update({name: (1, row(raw=raw)) for name, raw in raw_only.items()})
        # Cross-release arms start the lose child in the old source directory.
        # Only boot/reopen consume this case name in the upgrading release.
        case = scenario.removeprefix('physical-old-') if scenario != 'physical' else 'X'
        installed = peer.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'ordinary_stage_*'").fetchall()
        assert bool(installed) == (scenario == 'physical')
        insert = 'INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)'
        if installed:
            task, agent, _, raw = bad[case][1]
            hit = db.insert_audit_log(task, agent, action, json.loads(raw))
            route = 'native'
        else:
            # Include gaps and survivors on both sides of the sole veto. No
            # post-install UPDATE is allowed to turn this into a dirty test.
            with peer:
                peer.execute(insert, (*good['blob'], 'old')).close()
                peer.execute(insert, ('foreign', 'peer', 'other', None, 'gap')).close()
                hit = peer.execute(insert, (*bad[case][1], 'old')).lastrowid
                peer.executemany(insert, [(*value, 'old') for value in good.values()]).close()
            route = 'backfill'
            assert not peer.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'ordinary_stage_*'").fetchall()
        stages = [tuple(r) for r in peer.execute('SELECT * FROM audit_log WHERE action=? ORDER BY id', (action,))]
        assert authenticated_omitted_result(db, **oracle) is None
        print('PHYSICAL seeded', route, case, parent, sid, key, hit, len(stages), flush=True)
        return SimpleNamespace(action=action, good=good, bad=bad, raw_only=raw_only, oracle=oracle,
            original=dict(result), insert=insert, case=case, hit=hit, stages=stages, route=route)


def _physical_image(c: sqlite3.Connection, p: Any) -> tuple:
    rows = tuple(map(tuple, c.execute('SELECT * FROM audit_log WHERE action=? ORDER BY id', (p.action,))))
    proof = tuple(map(tuple, c.execute('SELECT * FROM ordinary_stage_proof ORDER BY id')))
    assert [r[0] for r in rows] == [r[0] for r in proof]
    assert all(r[-1] == (r[3] if r[1] == r[2] else 2) for r in proof)
    return rows, proof


def _physical_answer(f: Any, allowed: bool) -> None:
    p = f.physical
    assert authenticated_omitted_result(f.db, **p.oracle) == (p.original if allowed else None)
    assert eligible(f.org.orchestrator, f.db.get_task(f.parent)) is allowed


async def _physical_veto(f: Any, route: str, case: str, ident: int, start: int) -> None:
    p = f.physical
    index, row = p.bad[case]
    dirty = route == 'plain'
    with closing(_reader(f)) as check:
        before = _physical_image(check, p)
        assert check.execute('SELECT task_id,agent,action,payload FROM audit_log WHERE id=?',
                             (ident,)).fetchone() == row
        assert check.execute('SELECT state FROM ordinary_stage_proof WHERE id=?', (ident,)).fetchone() == (
            2 if dirty else int(index == 1),)
    assert authenticated_omitted_result(f.db, **p.oracle) is None
    # Discovery itself must hit the right guard. An eligible() control alone
    # says nothing about the real publisher or the absence of a put.
    sweep = len(f.stage_reads)
    await _periodic(f)
    assert len(f.stage_reads) > sweep >= start
    _no_entry(f, f.baseline, f.recovery_start, takes=0)
    _idle(f)
    reads = f.stage_reads[start:]
    assert reads and not f.errors
    for i, (seeks, unresolved, raw, _, _, target, failure) in enumerate(reads, start):
        assert i in f.stage_charges and p.fetches[i] == ([ident] if dirty else [])
        assert target['result_id'] == p.oracle['result_id'] and target['session'] == f.previous
        if dirty:
            assert len(seeks) == 8 and len(unresolved) == raw == 1
            expected = {'duplicate': 'ordinary_stage_duplicate', 'same': 'ordinary_stage_duplicate',
                        'malformed': 'JSONDecodeError', 'constant': 'ValueError'}
            assert failure == expected.get(case, 'ValueError' if case in p.raw_only else 'ordinary_stage_conflict'), (
                case, failure)
        else:
            assert len(seeks) == index and not unresolved and not raw and failure == 'ordinary_stage_conflict'
    with closing(_reader(f)) as reopened:
        assert _physical_image(reopened, p) == before
    print('PHYSICAL veto', route, case, ident, len(reads), failure, 'no put or claim', flush=True)


async def _physical_replacements(f: Any, peer: sqlite3.Connection) -> None:
    from runtime.infrastructure.db import stage_lookup

    p = f.physical
    hit = p.bad['X'][1]
    miss = p.good['clean']
    other = ('foreign', 'peer', 'other', None)

    def covered(row: tuple) -> int:
        task, agent, action, raw = row
        return f.db.insert_audit_log(task, agent, action, json.loads(raw) if raw else None)

    def image(c: sqlite3.Connection, i: int, j: int) -> tuple:
        rows = tuple(c.execute('SELECT * FROM audit_log WHERE id IN (?,?) ORDER BY id', (i, j)))
        return rows, _physical_image(c, p)

    def stale(i: int, original: tuple) -> None:
        # Use the *current* dirty bit. No PK, raw or equality precondition
        # should account for the validating connection rejecting old keys.
        old = next(r for r in original[1][1] if r[0] == i)
        assert old[1] == old[2] and old[-1] == 0
        fields = 'invalid=?,result_key=?,attempt_key=?,binding_key=?,sid=?,task_cell=?,task_json=?,agent_cell=?,agent_json=?'
        for c in (peer, f.conn):
            for sql, args in (
                ('UPDATE ordinary_stage_proof SET raw=certified WHERE id=?', (i,)),
                ('UPDATE ordinary_stage_proof SET certified=raw,' + fields + ' WHERE id=?', (*old[3:-1], i)),
                ('DELETE FROM ordinary_stage_proof WHERE id=?', (i,)),
                ('REPLACE INTO ordinary_stage_proof(id) VALUES (?)', (i,)),
            ):
                with f.db._lock, c, patch.object(stage_lookup, '_project', wraps=stage_lookup._project) as compare:
                    try:
                        c.execute(sql, args).close()
                    except sqlite3.DatabaseError as exc:
                        if 'certified=raw' not in sql:
                            assert str(exc) == {'UPDATE': 'stage dirty bit refused', 'DELETE': 'stage still present',
                                                'REPLACE': 'stage insertion refused'}[sql.split()[0]]
                        else:
                            if c is peer:
                                assert 'no such function: ordinary_stage_matches' in str(exc)
                                compare.assert_not_called()
                            else:
                                assert 'stage certification refused' in str(exc)
                                cells, encoding = compare.call_args.args
                                assert compare.call_count == 1 and cells == (
                                    'text', f.parent.encode(encoding), 'text', b'peer', 'text', hit[3].encode(encoding))
                    else:
                        raise AssertionError(('stale certification accepted', sql))
        print('PHYSICAL stale plain missing function, validator compared current X', i, flush=True)

    peer.execute('PRAGMA recursive_triggers=OFF').close()
    for op, source, destination, replacement in (
        ('update', miss, None, hit), ('replace', miss, None, hit), ('replace', hit, None, other),
        ('replace', other, None, hit), ('move', hit, None, hit), ('move', hit, miss, hit),
        ('move', other, hit, other), ('move', miss, hit, miss),
    ):
        i = covered(source)
        j = covered(destination) if destination else i + 1
        original = image(peer, i, j)
        prior = source == hit or destination == hit
        _physical_answer(f, not prior)
        if prior:
            await _physical_veto(f, 'native', 'X', i if source == hit else j, len(f.stage_reads))
        if op == 'move':
            sql, args = ('UPDATE OR REPLACE' if destination else 'UPDATE') + ' audit_log SET id=? WHERE id=?', (j, i)
            survivor = j
        elif op == 'update':
            sql, args = 'UPDATE audit_log SET task_id=?,agent=?,action=?,payload=? WHERE id=?', (*replacement, i)
            survivor = i
        else:
            sql, args = 'REPLACE INTO audit_log VALUES (?,?,?,?,?,?)', (i, *replacement, 'replace')
            survivor = i
        for commit in (False, True):
            assert peer.execute(sql, args).rowcount == 1
            changed = image(peer, i, j)
            assert [r[:5] for r in changed[0]] == [(survivor, *replacement)]
            active = [(r[0], r[-1]) for r in changed[1][1] if r[0] in (i, j)]
            assert active == ([] if replacement == other else [(survivor, 2)])
            with closing(_reader(f)) as reader:
                assert image(reader, i, j) == original
            if commit:
                peer.commit()
            else:
                peer.rollback()
            with closing(_reader(f)) as reopened:
                assert image(reopened, i, j) == image(peer, i, j) == (changed if commit else original)
            if not commit:
                _physical_answer(f, not prior)
        if op == 'update':
            stale(i, original)
            assert image(peer, i, j) == changed
        if replacement == hit:
            await _physical_veto(f, 'plain', 'X', survivor, len(f.stage_reads))
        _physical_answer(f, replacement != hit)
        with peer:
            assert peer.execute('DELETE FROM audit_log WHERE id=?', (survivor,)).rowcount == 1
        with closing(_reader(f)) as reopened:
            assert not image(reopened, i, j)[0]
        _physical_answer(f, True)
        print('PHYSICAL rollback and commit', op, i, j, active, 'hit', replacement == hit, flush=True)


async def _physical_delivery(f: Any) -> None:
    p = f.physical
    assert f.recovery_start == _attempts(f) == (0,) * 6 and _watermark(f) == f.baseline
    with closing(sqlite3.connect(f.db_path, timeout=0)) as peer:
        rows, proof = _physical_image(peer, p)
        assert list(rows) == p.stages and all(r[-1] == 0 or r[0] == p.hit for r in proof)
        assert f.stage_reads, 'boot never reached omission'
        assert f.owned == [('seq_source_wait_set', True)]
        print('PHYSICAL boot', p.route, p.case, len(f.stage_reads), 'no publication', flush=True)
        await _physical_veto(f, p.route, p.case, p.hit, 0)
        with peer:
            assert peer.execute('DELETE FROM audit_log WHERE id=?', (p.hit,)).rowcount == 1
        _physical_answer(f, True)
        if p.route == 'native':
            await _physical_replacements(f, peer)
            for route in ('native', 'plain'):
                def commit(row: tuple) -> int:
                    if route == 'plain':
                        with peer:
                            return peer.execute(p.insert, (*row, 'plain')).lastrowid
                    task, agent, action, raw = row
                    with f.db.workflow_schema_transaction():
                        return f.db.insert_audit_log_uncommitted(task, agent, action, json.loads(raw))

                for case, (_, row) in p.bad.items():
                    if route == 'native' and (case in p.raw_only or case in ('blob-hit', 'X')):
                        continue
                    ident = commit(row)
                    await _physical_veto(f, route, case, ident, len(f.stage_reads))
                    with peer:
                        assert peer.execute('DELETE FROM audit_log WHERE id=?', (ident,)).rowcount == 1
                    _physical_answer(f, True)
                for case, row in p.good.items():
                    if case == 'blob' and route == 'native':
                        continue
                    ident = commit(row)
                    assert peer.execute('SELECT state FROM ordinary_stage_proof WHERE id=?', (ident,)).fetchone() == (
                        2 if route == 'plain' else 0,)
                    _physical_answer(f, True)
                    print('PHYSICAL allow', route, case, ident, flush=True)
        with closing(_reader(f)) as reopened:
            assert _physical_image(peer, p) == _physical_image(reopened, p)
            assert not peer.execute('SELECT 1 FROM ordinary_stage_proof WHERE id=?', (p.hit,)).fetchone()
            p.dirty = reopened.execute('SELECT id,task_id,agent,payload FROM audit_log '
                'JOIN ordinary_stage_proof USING(id) WHERE state=2 ORDER BY id').fetchall()
            assert [r[1:] for r in p.dirty] == ([(task, agent, raw) for task, agent, _, raw in p.good.values()]
                                              if p.route == 'native' else [])
    assert f.recovery_start == _attempts(f) and f.baseline == _watermark(f)
    p.clean = len(f.stage_reads)
    await _periodic(f)
    p.selected = len(f.stage_reads)
    assert p.clean < p.selected and f.puts == [f.parent] and not f.takes
    assert _queued_return(f).repair
    print('PHYSICAL sole hit removed', p.route, p.case, 'dirty positives', len(p.dirty), flush=True)


def _observe_stage_queries(stack: ExitStack, f: Any) -> None:
    """Capture SQLite's expanded statements on the real handle, never EXPLAIN in the meter."""
    from runtime.orchestrator import ordinary_return

    from runtime.infrastructure.db import stage_lookup
    from runtime.workflows.sequential_history import _sql_budgets

    absence = ordinary_return._absence
    f.stage_reads = []
    f.stage_charges = {}
    if hasattr(f, 'physical'):
        f.physical.fetches = {}

    def observed(conn: sqlite3.Connection, budget: _ReadBudget, **target: Any) -> None:
        assert f.db._lock._is_owned() and conn is f.conn and conn.in_transaction
        owner, meter = _sql_budgets.get()[-1]
        assert owner is conn and meter is budget
        deadline = budget.deadline
        queries, paid, bindings, decoded = [], [], [], []
        probes, decode = stage_lookup.probes, ordinary_return._stage

        def ledger() -> tuple:
            return budget.accepted_rows, budget.traversed, budget.consumed, budget.sql_steps

        before = ledger()

        def spent() -> tuple:
            return tuple(b - a for a, b in zip(before, ledger(), strict=True))

        def capture(statement: str) -> None:
            queries.append(statement)
            paid.append(spent())

        def bound(*args):
            # Observe key allocation and yielded arguments before SQLite expands them.
            initial = spent()
            for sql, values in probes(*args):
                bindings.append((sql, values, initial))
                yield sql, values

        def decoding(raw, current, decoder):
            assert current is budget
            decoded.append((raw, spent()))
            return decode(raw, current, decoder)

        failure = None
        try:
            with ExitStack() as scope:
                trace = scope.enter_context(f.db.observe_trace(capture))
                if getattr(f, 'sample', None) is None:
                    scope.enter_context(patch.object(stage_lookup, 'probes', bound))
                    scope.enter_context(patch.object(ordinary_return, '_stage', decoding))
                absence(conn, budget, **target)
        except Exception as exc:
            failure = getattr(exc, 'code', type(exc).__name__)
            raise
        finally:
            assert not trace.failed and deadline == budget.deadline
            assert _sql_budgets.get()[-1][1] is budget
            delta = spent()
            seeks = [q for q in queries if q.startswith('SELECT 1 FROM main.ordinary_stage_proof INDEXED BY')]
            dirty = [q for q in queries if 'LEFT JOIN main.audit_log AS a' in q]
            raw = sum(q.startswith('SELECT task_id,agent,payload FROM main.audit_log') for q in queries)
            assert all(v > 0 for v in delta[:3]) and len(seeks) <= 8 and len(dirty) <= 1
            # Savepoint probes have their own pinned answers and counters.
            # Never use one of them as proof of the actual claim or veto.
            if getattr(f, 'sample', None) is None:
                f.stage_charges[len(f.stage_reads)] = paid, bindings, decoded, deadline - time.monotonic()
            if hasattr(f, 'physical'):
                f.physical.fetches[len(f.stage_reads)] = [int(q.rsplit('=', 1)[1]) for q in queries
                    if q.startswith('SELECT task_id,agent,payload FROM main.audit_log WHERE id=')]
            f.stage_reads.append((seeks, dirty, raw, delta, ledger(), target, failure))
    stack.enter_context(patch.object(ordinary_return, '_absence', observed))


def _check_stage_queries(f: Any, *, veto: bool = False) -> None:
    """Map the actual index root page to the seek cursor and its full upper bound."""
    real = list(f.stage_charges)
    physical = getattr(f, 'physical', None)
    if physical:
        # The preceding boot and periodic vetoes were checked against their
        # then-current sole hit. Control reads are not publisher evidence.
        assert not veto and physical.clean < physical.selected <= f.writer_start
        real = [i for i in real if i >= physical.clean]
        assert any(i < physical.selected for i in real)
    assert real and any(bool(f.stage_reads[i][-1]) == veto for i in real)
    if f.phase == 'intact' or not veto:
        assert any(i < f.writer_start for i in real), 'missing selection proof'
        assert any(f.writer_start <= i < f.writer_end for i in real), 'missing writer proof'
    with closing(_reader(f)) as c:
        roots = dict(c.execute("SELECT rootpage,name FROM sqlite_schema WHERE type='index'"))
        objects, width = c.execute("SELECT count(*),max(length(CAST(name AS BLOB))+length(CAST(tbl_name AS BLOB))"
            "+length(CAST(sql AS BLOB))) FROM sqlite_schema WHERE name GLOB 'ordinary_stage_*'").fetchone()
        assert objects and width
        for i in real:
            seeks, dirty, raw, delta, used, target, failure = f.stage_reads[i]
            paid, bindings, decoded, remaining = f.stage_charges[i]
            statements = len(paid)
            charges = paid[4:4 + len(seeks)]
            writer = hasattr(f, 'writer_start') and f.writer_start <= i < f.writer_end
            # The original delivery passed selection before the dropped take.
            # The periodic repair and every reopen read see the committed hit.
            if veto and f.phase == 'periodic':
                assert any(j < f.peer_commit for j in real) and any(j >= f.peer_commit for j in real)
                assert not writer and bool(failure) == (i >= f.peer_commit)
                if i < f.peer_commit:
                    assert len(seeks) == 8 and dirty and not raw
            else:
                assert bool(failure) == (veto and (writer or f.phase != 'intact'))
            assert seeks and len(seeks) == len(charges) == len(bindings)
            assert remaining > 0 and all(value <= limit for value, limit in zip(used, (8192, 65536, 64 << 20, 2000000)))
            if dirty:
                assert len(seeks) == 8
            else:
                assert failure == 'ordinary_stage_conflict'
            expected_raw = (writer or f.phase == 'reopen') and f.scenario in (
                'peer-dirty-miss', 'peer-malformed-miss', 'peer-dirty-stop', 'peer-malformed-stop')
            if physical:
                assert physical.fetches[i] == [r[0] for r in physical.dirty]
                assert raw == len(physical.dirty)
                assert target['result_id'] == physical.oracle['result_id'] and target['session'] == f.previous
            else:
                assert raw == int(expected_raw), (f.mode, i, raw)
            assert statements == 4 + len(seeks) + len(dirty) + raw, (statements, len(seeks), raw)
            # Two schemas, one metadata reservation and its object visits,
            # the seal and the keys are charged before the first seek.
            key_bytes = 8192 + 4 * sum(len(target[k]) for k in ('task_id','agent','session','attempt_id','binding_id'))
            metadata = objects * (512 + width * 4)
            reserved = metadata + key_bytes
            assert [p[:3] for p in paid[:4]] == [
                (0, 1, 0), (0, 2 * objects + 3, metadata),
                (objects, 2 * objects + 4, metadata), (objects + 1, 2 * objects + 5, metadata)]
            assert bindings[0][2][:3] == (objects + 1, 2 * objects + 6, reserved)
            for n, charge in enumerate(charges, 1):
                assert charge[:3] == (objects + 1 + n, 2 * objects + 6 + n, reserved), (charge, objects, reserved)
            assert delta[3] > 0 and delta[3] % 1000 == 0
            rows, work, size, _ = charges[-1]
            assert len(decoded) == raw
            if dirty:
                assert paid[4 + len(seeks)][:3] == (rows, work + 1, size + 8192)
            if not raw:
                assert delta[:3] == (rows, work + 2 * len(dirty), size + 8192 * len(dirty))
            elif physical:
                # Every committed plain positive must be fetched and decoded
                # in order in both fresh views, including nested and BLOB data.
                last = size + 8192
                for n, ((_, task, agent, stored), (payload, at_decode)) in enumerate(
                        zip(physical.dirty, decoded, strict=True), 1):
                    assert type(payload) is type(stored) and payload == stored and payload.isascii()
                    assert paid[4 + len(seeks) + n][:3] == at_decode[:3]
                    assert at_decode[0] == rows + n and at_decode[1] >= work + 1 + 2 * n
                    assert at_decode[2] >= last + 768 + 4 * (len(task.encode()) + len(agent.encode())) + len(stored)
                    last = at_decode[2]
                assert delta[0] == rows + raw and delta[1] > at_decode[1] and delta[2] > last
            else:
                # Only these peer cases have a dirty row. Verify the actual
                # physical cells, not just the decoder count or a later total.
                (payload, at_decode), = decoded
                (task, agent, stored), = c.execute(
                    'SELECT task_id,agent,payload FROM audit_log JOIN ordinary_stage_proof USING(id) WHERE state=2')
                assert (task, agent, stored) == (f.parent, 'foreign', payload)
                assert payload.isascii()
                fetched = size + 8192 + 768 + 4 * (len(task.encode()) + len(agent.encode())) + len(payload)
                assert paid[-1][:3] == at_decode[:3] == (rows + 1, work + 3, fetched)
                if type(payload) is bytes:
                    assert failure == 'ValueError' and payload == b'{"result_id":-71,"result_id":-71}'
                    assert delta[:3] == (rows + 1, work + 8, fetched + 512 + 24 * len(payload))
                else:
                    assert len(json.loads(payload)) == 4
                    assert delta[:3] == (rows + 1, work + 9 + int(not failure),
                                         fetched + 192 + 2048 + 4 * 192 + len(payload))

            expected = [(), (str(target['result_id']).encode(),), (target['attempt_id'].encode(),),
                        (target['binding_id'].encode(),)]
            expected.extend([(target['session'].encode(), target['agent'].encode(), target['task_id'].encode())] * 4)
            indexes = []
            for sql, (query, args, _), values in zip(seeks, bindings, expected[:len(seeks)], strict=True):
                assert args == values and all(type(v) is bytes for v in args)
                expanded = query
                for value in values:
                    expanded = expanded.replace('?', "x'" + value.hex() + "'", 1)
                assert expanded == sql and ('WHERE state=0 AND' if values else 'WHERE state=1 LIMIT') in sql
                plan = [r[3] for r in c.execute('EXPLAIN QUERY PLAN ' + query, args)]
                assert len(plan) == 1 and 'SEARCH' in plan[0] and 'SCAN' not in plan[0], plan
                program = c.execute('EXPLAIN ' + query, args).fetchall()
                assert not any(r[1] in ('OpenAutoindex', 'SorterOpen', 'Rewind', 'OpenEphemeral') for r in program)
                seek, = [r for r in program if r[1] == 'SeekGE']
                stop, = [r for r in program if r[1] == 'IdxGT']
                assert seek[2:6] == stop[2:6] and int(seek[5]) == len(values) + 1
                page, = [r[3] for r in program if r[1:3] == ('OpenRead', seek[2])]
                indexes.append(roots[page])
                assert indexes[-1] in plan[0] and 'LIMIT 1' in sql
            assert indexes == ['ordinary_stage_' + key for key in (
                'state', 'result_key', 'attempt_key', 'binding_key', 'agent_cell_task_cell',
                'agent_cell_task_json', 'agent_json_task_cell', 'agent_json_task_json')][:len(seeks)]
            print('INDEXED', f.mode, 'writer' if writer else 'selection', 'statements', statements,
                  'full seeks', len(seeks), 'hit', int(not dirty), 'dirty PK', raw,
                  'decoded bytes', sum(len(p) for p, _ in decoded), 'precharged', 'ms left', int(remaining * 1000),
                  'delta', delta, 'used', used, 'remaining',
                  tuple(limit - n for limit, n in zip((8192, 65536, 64 << 20, 2000000), used)), flush=True)
            if not dirty:
                continue
            plan = [r[3] for r in c.execute('EXPLAIN QUERY PLAN ' + dirty[0])]
            assert len(plan) == 2 and 'ordinary_stage_state' in plan[0] and 'INTEGER PRIMARY KEY' in plan[1]
            assert all('SEARCH' in line for line in plan)


def _observe_volume(stack: ExitStack, f: Any) -> None:
    from runtime.orchestrator import ordinary_return
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows._read_exhaustion import ReadExhaustion
    f.business = TaskInvocation._business_uncommitted
    f.probes, f.actual, f.discovery = [], [], []
    f.sample = None
    check, decode = ordinary_return.check_omission, ordinary_return._stage
    prepare = TaskInvocation._prepare

    def preparing(owner: Any) -> None:
        if not hasattr(f, 'samples') or owner.task.id != f.parent:
            return prepare(owner)
        assert owner.metadata['ordinary_return'] and not f.db._lock._is_owned()
        with patch.object(f, 'preparing', owner, create=True):
            prepare(owner)
        assert f.actual == ['selection', 'prepare']

    def business(owner: Any, entry: Any, manager: Any = None) -> Any:
        if hasattr(f, 'samples') and owner.task.id == f.parent:
            assert manager is not None and f.db._lock._is_owned() and f.conn.in_transaction
            assert f.sized == ['selection'] and f.actual == ['selection', 'prepare']
            try:
                _volume_samples(f, owner, entry, manager)
            except Exception as exc:
                # Retire the genuine prelaunch owner through its native defer
                # path. _advance raises this exact failure after retirement.
                from runtime.orchestrator.task_pause import DeferredRootPause
                f.errors.append(exc)
                raise DeferredRootPause('private probe failed before claim') from exc
        return f.business(owner, entry, manager)

    def measured(db: Any, task: dict, budget: _ReadBudget, **kwargs: Any) -> tuple | None:
        if not hasattr(f, 'samples') or task['id'] != f.parent:
            try:
                return check(db, task, budget, **kwargs)
            except Exception as error:
                import traceback
                print('PREFIX check failed', type(error).__name__, getattr(error, 'code', None),
                      [(frame.name, frame.lineno) for frame in traceback.extract_tb(error.__traceback__)],
                      budget.accepted_rows, budget.traversed, budget.consumed, flush=True)
                raise
        assert f.db._lock._is_owned() and f.conn.in_transaction
        selection = 'writer' if 'writer' in f.sized else 'selection'
        if hasattr(f, 'preparing'):
            assert kwargs['invocation'] is f.preparing and not f.preparing.journal_entered
            selection = 'prepare'
        if kwargs.get('repair') and not kwargs.get('invocation'):
            selection = 'rediscovery'
        label = f.sample or (selection, 'actual')
        count = size = statements = 0
        cause = None

        def observed(raw: str | bytes, meter: _ReadBudget, *decoder: json.JSONDecoder) -> dict:
            nonlocal count, size
            assert meter is budget
            count += 1
            size += len(raw if type(raw) is bytes else raw.encode())
            return decode(raw, meter, *decoder)

        def query(_: str) -> None:
            nonlocal statements
            statements += 1

        started = time.monotonic_ns()
        with patch.object(ordinary_return, '_stage', observed), f.db.observe_trace(query) as trace:
            try:
                identity = check(db, task, budget, **kwargs)
                assert identity and identity[3:5] == (f.parent, MANAGER)
                assert identity[6:9] == (f.step, f.previous, f.oracle['result_id'])
                assert identity[11][0] == f.children[0]
            except Exception as error:
                error_code = str(error)
                failure = error.__cause__
                cause = failure.dimension if isinstance(failure, ReadExhaustion) else getattr(
                    error, 'code', type(error).__name__)
                if type(error) is ValueError and error_code == 'ordinary_competing_owner':
                    cause = error_code
                raise
            finally:
                f.probes.append((count, size, cause))
                print('OMISSION', *label, 'raw', count, size, 'rows/work/bytes/VM/sql/ns', budget.accepted_rows,
                      budget.traversed, budget.consumed, budget.sql_steps, statements, time.monotonic_ns() - started,
                      'remaining ms', int((budget.deadline - time.monotonic()) * 1000), 'cause', cause, flush=True)
                assert not trace.failed
        if f.sample is None:
            assert (count, size) == (0, 0), 'clean indexed lookup decoded covered history'
            if selection == 'rediscovery':
                f.discovery.append(identity)
            else:
                f.actual.append(label[0])
        return identity

    stack.enter_context(patch.object(TaskInvocation, '_business_uncommitted', business))
    stack.enter_context(patch.object(ordinary_return, 'check_omission', measured))
    stack.enter_context(patch.object(TaskInvocation, '_prepare', preparing))


def _live_claim(f: Any, sid: str, binding: dict) -> None:
    """The provider is still waiting for input to return. No POST for U yet."""
    assert sid != f.previous and f.inputs.count((f.parent, MANAGER, sid)) == 1
    assert f.handles[sid].poll() is None
    assert f.org.sessions.get_by_session(sid) == (f.parent, MANAGER)
    owner, = [v for v in f.commits if v.session_id == sid]
    assert owner.admitted and owner.attempt_committed and owner.owner == 'ordinary'
    assert owner.task.id == f.parent and owner.task.current_session_id == f.previous
    assert owner.task.orchestration_step_count == f.step and owner.task.block_kind == 'delegated'
    assert f.claims.count((f.parent, 'in_progress', 'delegated', f.step + 1)) == 1
    prior = f.prior and f.step == 3
    first_return = f.prior in PRIOR_REPEAT and f.step == 4
    if prior:
        assert owner.join_owner and not owner.join_owner[2] and owner.event_owner is None
        assert owner.join_owner[1][9:11] == (3, f.previous)
        assert [m[0] for m in owner.join_owner[1][14]] == f.members
    elif f.variant in TERMINAL_CASES and not first_return:
        taken, inputs, puts = f.original
        paid = {'join-sweep': 1, 'join-resume': 2}.get(f.loss, 0)
        assert (*taken, *([f.parent] * (paid + 1))) == tuple(f.takes) == tuple(f.puts) == (*puts, *([f.parent] * paid))
        assert tuple(f.inputs) == (*inputs, (f.parent, MANAGER, sid))
        assert owner.join_owner and len(owner.join_owner[2]) == paid
        proof = owner.join_owner[1]
        assert proof[9:11] == (f.step, f.previous)
        ids = [f.children[0], *([f.trigger] if f.variant.endswith('-later') else [])] if (
            f.variant in DIRECT_TERMINALS) else f.members
        assert [m[0] for m in proof[14]] == ids
    if not first_return and (prior or f.scenario in (*RECOVERED_JOINS, *HELD_EVENTS, 'direct-terminal', 'joint')):
        assert 'ordinary_return' not in owner.metadata
        assert len(f.deliveries) == int(f.variant in ('prior-retry', 'retry-stop') or f.prior in PRIOR_REPEAT and f.step == 5)
    elif f.phase == 'mail' and f.step == 6:
        assert 'ordinary_return' not in owner.metadata and f.delivered == [f.first_notice, f.second_notice]
    elif f.phase != 'ordinary' and (f.phase == 'volume' or f.deliveries or f.phase in ('periodic', 'boot')):
        item = owner.metadata['ordinary_return']
        if f.phase in ('collision', 'mail'):
            assert item is f.winner
        else:
            assert item is f.deliveries[-1]
        trace = [r for r in f.org.orchestrator._workflow_continuation._return_trace if r[0] == item.started]
        phases = [('select', 'repair' if item.repair else 'original', False)]
        if f.phase == 'collision' and f.scenario == 'pending' and not item.repair:
            phases.extend([('take', 'worker', False), ('worker', 'move', False)])
        phases.extend([('take', 'worker', False), ('writer', 'claimed', True)])
        assert [(r[1], r[2], r[4]) for r in trace if r[1] != 'put'] == phases, trace
        assert len([r for r in trace if r[1] == 'put']) == 1
        print('RETURN phases', f.mode, trace, flush=True)
        assert item.identity[3:8] == (f.parent, MANAGER, 'engineering', f.step, f.previous)
        assert item.identity[11][0] == f.children[-1]
        if f.prior in PRIOR_FEEDBACK:
            assert item is f.expected_tag
        if f.scenario in ('spent', 'later'):
            assert item.identity[-1] == (f.receipt,)
            assert f.lineage_checks == ['selection', 'writer'] * (f.step - 3)
            assert (item.identity[8] == f.spawn[0]) == (f.step == 4)
            assert (item.identity[11][0] == f.spawn[1]) == (f.step == 4)
        if (f.scenario == HISTORICAL or f.variant == 'plain-prior-stop' and not first_return
                or f.scenario in TERMINAL_RETURNS and f.phase == 'periodic'):
            assert f.lineage_checks == ['selection', 'writer']
        if f.scenario == 'lineage-child':
            assert item.identity[11][-1] == f.lineage
            assert f.lineage_checks == ['selection', 'writer']
        if f.phase in ('collision', 'mail'):
            assert item.repair == f.expect_repair
            assert sum(d is item for d in f.deliveries) == 1 + int(f.scenario == 'pending' and not item.repair)
        elif f.scenario == 'preclaim-held' or f.scenario == HISTORICAL and f.phase == 'periodic':
            assert f.phase == 'periodic' and item.repair and f.deliveries == [item]
        elif f.phase == 'periodic' or f.phase == 'volume' and f.loss == 'drop':
            assert item.repair
            rounds = 2 if (f.scenario, f.step) in (('retry-child', 6), ('later', 5)) else 1
            assert [d.repair for d in f.deliveries] == [False, True] * rounds
            assert f.deliveries[-2].identity == item.identity
        else:
            assert item.repair == (f.phase == 'boot')
            assert len(f.deliveries) == 1 + int(f.prior in PRIOR_REPEAT and f.step == 5)
    with closing(_reader(f)) as reader:
        reader.execute('BEGIN')
        if f.scenario.startswith('dense-'):
            _persistent_volume(reader, f, 'before POST')
        if f.phase == 'volume':
            assert reader.execute(*f.volumes).fetchone() == f.volume
            assert reader.execute('SELECT output_summary FROM task_results WHERE task_id=?',
                                  (f.children[0],)).fetchall() == [(f.summary,)]
            assert f.actual == ['selection', 'prepare', 'writer']
            if f.loss == 'drop':
                assert f.discovery and all(key == owner.metadata['ordinary_return'].identity for key in f.discovery)
            print('VOLUME committed at executor', f.actual, 'rediscovery', len(f.discovery), flush=True)
        task, = reader.execute('SELECT assigned_agent,team,status,block_kind,current_session_id,'
            'orchestration_step_count FROM tasks WHERE id=?', (f.parent,))
        assert task == (MANAGER, 'engineering', 'in_progress', None, sid, f.step + 1)
        if prior or f.scenario in (*RECOVERED_FANOUT, 'joint'):
            assert json.loads(owner.task.active_fanout)['children_ids'] == f.members
            assert reader.execute('SELECT active_fanout FROM tasks WHERE id=?', (f.parent,)).fetchone() == (None,)
            join, = reader.execute("SELECT payload FROM audit_log WHERE action='fanout_join' AND task_id=?",
                                   (f.parent,)).fetchall()
            assert json.loads(join[0])['children_ids'] == f.members
            print('JOIN one fanout_join and clear at claim', f.members, sid, flush=True)
        if f.variant in DIRECT_TERMINALS and not prior and not first_return:
            assert reader.execute('SELECT active_chain,active_fanout,note FROM tasks WHERE id=?',
                                  (f.parent,)).fetchone() == (None, None, None)
            joins = reader.execute("SELECT id FROM audit_log WHERE task_id=? AND action='fanout_join'",
                                   (f.parent,)).fetchall()
            assert joins == ([(f.old_join,)] if hasattr(f, 'old_join') else [])
        if f.scenario == 'legacy' or f.variant in LEGACY_FAILURES:
            assert not reader.execute('SELECT 1 FROM authority_policy_v2_session_bindings').fetchone()
            assert binding == dict(session_id=sid, mode='legacy_static')
            summary, carrier = reader.execute('SELECT output_summary,decision_json FROM task_results '
                'WHERE session_id=?', (f.previous,)).fetchone()
            if f.variant in LEGACY_FAILURES:
                assert json.loads(carrier)['action'] == 'fanout'
            else:
                assert carrier is None and json.loads(summary) == dict(action='delegate', agent=WORKER, prompt='ordinary work')
            print('LEGACY decision, no v2 binding', f.previous, flush=True)
        else:
            row, = reader.execute('SELECT binding_id,team,selector_id FROM authority_policy_v2_session_bindings '
                'WHERE root_task_id=? AND manager_agent=? AND manager_session_id=?', (f.parent, MANAGER, sid))
            assert row == (binding['binding_id'], 'engineering', binding['selector_id'])
        starts = [json.loads(raw) for raw, in reader.execute(
            "SELECT payload FROM audit_log WHERE task_id=? AND agent=? AND action='session_start' ORDER BY id",
            (f.parent, MANAGER))]
        assert len(starts) == f.step + 1 and starts[-1]['session_id'] == sid
        assert all(start['invocation_purpose'] == 'manager_decision' for start in starts)
        assert not reader.execute('SELECT 1 FROM task_results WHERE session_id=?', (sid,)).fetchone()
        assert not reader.execute('SELECT 1 FROM workflow_seq_inbox_deliveries WHERE session_id=?', (sid,)).fetchone()
        raw, = reader.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                              (getattr(f, 'outer', f.parent),)).fetchone()
        entry, = json.loads(raw)['entries']
        assert (entry['id'], entry['session_id'], entry['owner']) == (owner.identity, sid, 'ordinary')
        assert entry['phase'] in ('possible_launch', 'action_started', 'running')
    print('LIVE claim before POST', f.mode, f.step + 1, sid, entry['phase'], flush=True)


def _scale_observers(stack: ExitStack, f: Any) -> None:
    """Clock the serial child and manager. Keep SQL probes out of timing runs."""
    from runtime.orchestrator import canonical_roster, task_pause, workflow_continuation as bridge

    now = time.monotonic_ns
    update, audit = f.db.update_task, f.db.insert_audit_log_uncommitted

    def terminal(task_id: str, **kwargs: Any) -> Any:
        result = update(task_id, **kwargs)
        if task_id in f.children and kwargs.get('status') == 'completed':
            f.clock.append(('terminal', task_id, now()))
        return result

    def inserted(task_id: str, agent: str, action: str, *args: Any, **kwargs: Any) -> int:
        result = audit(task_id, agent, action, *args, **kwargs)
        if action == 'session_start' and task_id == getattr(f, 'parent', None):
            f.clock.append(('start_audit', task_id, now()))
        return result

    stack.enter_context(patch.object(f.db, 'update_task', terminal))
    # The live ordinary writer commits directly. Capture alone can precede a rollback.
    complete = getattr(f.db, 'complete_claimed_task', None)
    if complete is not None:
        def claimed(claim: Any, **kwargs: Any) -> bool:
            won = complete(claim, **kwargs)
            if won is True and claim.task_id in f.children:
                f.clock.append(('terminal', claim.task_id, now()))
            return won

        stack.enter_context(patch.object(f.db, 'complete_claimed_task', claimed))
    stack.enter_context(patch.object(f.db, 'insert_audit_log_uncommitted', inserted))
    store = f.db._task_pause_store
    writer = store.writer

    def measured_writer(*args: Any, **kwargs: Any) -> Any:
        owner = kwargs.get('invocation')
        done = kwargs.get('committed')
        if (owner is not None and owner.commit_entered and kwargs.get('commit_guard') is not None and done is not None
                and owner.task.id == getattr(f, 'parent', None)):
            def after_commit() -> None:
                f.clock.append(('committed', owner.task.id, now()))
                done()

            kwargs['committed'] = after_commit
            if hasattr(f, 'views'):
                kwargs['commit_guard'] = timed('terminal', kwargs['commit_guard'])
        return writer(*args, **kwargs)

    stack.enter_context(patch.object(store, 'writer', measured_writer))
    if f.scenario.startswith('time-'):
        return

    # The outer operation owns the label. In particular the writer calls
    # eligible again and must account for its own fresh dependency view.
    local = threading.local()
    f.views, f.locks, f.plans = [], [], {}
    f.sampling = f.phase == 'boot'
    orch = f.org.orchestrator

    def label(target: Any, name: str, stage: str) -> None:
        call = getattr(target, name)

        def scoped(*args: Any, **kwargs: Any) -> Any:
            if not f.sampling or getattr(local, 'stage', None):
                return call(*args, **kwargs)
            local.stage = stage
            try:
                return call(*args, **kwargs)
            finally:
                local.stage = None

        stack.enter_context(patch.object(target, name, scoped))

    label(run_step, '_enqueue_parent_if_waiting', 'original')
    label(orch._workflow_continuation, 'wake', 'discovery')
    label(task_pause.TaskInvocation, '_commit_local', 'writer')
    label(orch._workflow_continuation, 'prompt_context', 'prompt')
    label(task_pause, 'eligible', 'eligibility')
    label(run_step, '_progress_passive_chain_owner', 'passive')
    for name in ('ordinary_children', 'ready', 'delegated_entry'):
        if hasattr(bridge, name):
            label(bridge, name, 'prepared')

    # Time only outer ownership. Do not take DB here, or record a nested
    # acquisition as a new wait. Delegate to the actual contexts unchanged.
    lock = f.db._lock
    acquire, release = lock.acquire, lock.release

    def acquired(*args: Any, **kwargs: Any) -> bool:
        stage = getattr(local, 'stage', None)
        if not stage or lock._is_owned():
            return acquire(*args, **kwargs)
        start = now()
        ok = acquire(*args, **kwargs)
        if ok:
            local.db = (stage, start, now())
        return ok

    def released() -> None:
        outer = getattr(local, 'db', None)
        release()
        if outer and not lock._is_owned():
            stage, start, held = outer
            local.db = None
            f.locks.append((stage, 'db', held - start, now() - held))

    stack.enter_context(patch.object(lock, 'acquire', acquired))
    stack.enter_context(patch.object(lock, 'release', released))

    @contextmanager
    def timed(name: str, guard: Any) -> Any:
        stage = getattr(local, 'stage', None)
        if not stage or getattr(local, name, False):
            with guard as value:
                yield value
            return
        start = now()
        with guard as value:
            held = now()
            setattr(local, name, True)
            try:
                yield value
            finally:
                setattr(local, name, False)
                f.locks.append((stage, name, held - start, now() - held))

    def guard_factory(target: Any, method: str, name: str) -> None:
        guard = getattr(target, method)

        def measured(*args: Any, **kwargs: Any) -> Any:
            context = guard(*args, **kwargs)
            return timed(name, context) if getattr(local, 'stage', None) else context

        stack.enter_context(patch.object(target, method, measured))

    guard_factory(canonical_roster, 'canonical_roster', 'roster')
    guard_factory(orch._sessions, 'binding_lease', 'binding')
    guard_factory(store, 'gate', 'root')
    move = f.db._team_move_coordinator
    gate = move.gate

    class MoveGate:
        def __getattr__(self, key: str) -> Any:
            return getattr(gate, key)

        def __enter__(self) -> Any:
            scope = timed('move', gate)
            if not hasattr(local, 'gates'):
                local.gates = []
            value = scope.__enter__()
            local.gates.append(scope)
            return value

        def __exit__(self, *args: Any) -> Any:
            return local.gates.pop().__exit__(*args)

    stack.enter_context(patch.object(move, 'gate', MoveGate()))

    original = bridge._observe_in_view
    create = _ReadBudget.__init__

    def ledger(meter: _ReadBudget, *args: Any, **kwargs: Any) -> None:
        create(meter, *args, **kwargs)
        if getattr(local, 'budgets', None) is not None:
            local.budgets.append(meter)

    def view(conn: sqlite3.Connection, db: Any, key: str, **kwargs: Any) -> Any:
        stage = getattr(local, 'stage', None)
        if not stage or key != f.parent or db is not f.db:
            return original(conn, db, key, **kwargs)
        assert conn is f.conn and lock._is_owned() and conn.in_transaction
        assert getattr(local, 'budgets', None) is None
        budgets = []
        factory = conn.row_factory
        statements = rows = payload = 0
        plans = f.plans.setdefault(stage, {})

        def query(sql: str) -> None:
            nonlocal statements
            statements += 1
            if sql.lstrip().split(None, 1)[0].upper() in ('SELECT', 'WITH'):
                plans[sql] = plans.get(sql, 0) + 1

        def row(cursor: sqlite3.Cursor, values: tuple) -> Any:
            nonlocal rows, payload
            rows += 1
            payload += sum(len(v.encode()) if isinstance(v, str) else len(v)
                           for v in values if isinstance(v, (str, bytes)))
            return factory(cursor, values) if factory else values

        trace = None
        local.budgets = budgets
        start = now()
        try:
            with db.observe_trace(query) as trace:
                conn.row_factory = row
                try:
                    return original(conn, db, key, **kwargs)
                finally:
                    conn.row_factory = factory
        finally:
            local.budgets = None
            end = now()
            assert trace is not None and not trace.failed and lock._is_owned()
            charges = [(b.accepted_rows, b.traversed, b.consumed, b.sql_steps,
                        int((b.deadline - end / 1e9) * 1000)) for b in budgets]
            f.views.append((stage, key, statements, rows, payload, end - start, charges))

    stack.enter_context(patch.object(_ReadBudget, '__init__', ledger))
    stack.enter_context(patch.object(bridge, '_observe_in_view', view))


def _scale_report(f: Any) -> None:
    """Explain actual private reads after worker retirement, outside timing."""
    import hashlib
    import re
    import resource
    from collections import Counter

    if not hasattr(f, 'views'):
        return
    f.sampling = False
    assert not f.db._lock._is_owned()
    with closing(_reader(f)) as reader:
        for stage, statements in f.plans.items():
            plans = Counter()
            for sql, count in statements.items():
                with closing(reader.execute('EXPLAIN QUERY PLAN ' + sql)) as plan:
                    for _, _, _, detail in plan:
                        if detail.startswith(('SCAN ', 'SEARCH ')):
                            plans[detail.split(' (')[0]] += count
                        if detail.startswith(('SCAN e USING ', 'SCAN workflow_coding_runs ')):
                            # Identify the actual statement behind a scan label
                            # without retaining the fixture's bound values.
                            shape = ' '.join(re.sub(r"'(?:''|[^'])*'", '?', sql).split())
                            print('KEY PLAN', f.mode, stage, count, detail,
                                  hashlib.sha256(shape.encode()).hexdigest(), flush=True)
            statements.clear()
            print('PLAN', f.mode, stage, json.dumps(plans, sort_keys=True), flush=True)
    print('COST', f.mode, json.dumps(dict(views=f.views, locks=f.locks,
          maxrss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)), flush=True)
    if any(kind == 'commit' and key == f.parent for kind, key, _ in f.clock):
        labels = Counter(row[0] for row in f.views)
        assert labels['eligibility'] and labels['prepared'] and labels['writer'], labels
        assert all(row[1] == f.parent for row in f.views)
        assert {'root', 'move', 'binding', 'db', 'terminal'} <= {
            name for stage, name, *_ in f.locks if stage == 'writer'}



def _heartbeat(f: Any, key: str) -> None:
    """Commit a real dispatcher tick in the gap, outside the consumed-owner fence."""
    from runtime.daemon.dispatcher import Dispatcher

    def image() -> tuple:
        with closing(_reader(f)) as peer:
            peer.row_factory = sqlite3.Row
            peer.execute('BEGIN').close()
            task = dict(peer.execute('SELECT * FROM tasks WHERE id=?', (key,)).fetchone())
            recovery, = peer.execute('SELECT * FROM task_completion_recoveries WHERE task_id=?', (f.children[0],))
            assert recovery['state'] == 'callback_consumed'
            report, = peer.execute('SELECT * FROM task_results WHERE id=?', (recovery['accepted_result_id'],))
            return task, tuple(recovery), tuple(report)

    assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
    before, *receipt = image()
    Dispatcher(f.state).heartbeat(f.org.slug, key, attachment=f.org)
    after, *current = image()
    changed = {name for name in before if before[name] != after[name]}
    assert changed == {'last_heartbeat', 'updated_at'} and receipt == current, changed
    print('TICK', f.mode, key, sorted(changed), 'same consumed receipt and result', flush=True)


def _displaced_publications(f: Any, publish: Any, lock: Any, effect: Any) -> None:
    """Challenge the actual bound-loop predicate after the committed effect."""
    db = f.db
    read = db.get_task
    child, = f.children
    parent = read(f.parent)
    cuts = [(child, dict(current_session_id=f.previous)), (child, dict(parent_task_id=None)),
            (child, dict(note='replaced')), (f.parent, dict(revision_count=parent.revision_count + 1)),
            (f.parent, dict(cancelled_at=datetime.now(timezone.utc)))]
    if parent.active_chain:
        cuts.extend([(f.parent, dict(active_chain=None)),
                     (json.loads(parent.active_chain)['current_child_id'], dict(parent_task_id=None))])
    if parent.active_fanout:
        cuts.append((f.parent, dict(active_fanout=None)))
    before = _watermark(f), list(f.puts), parent
    observed = []

    def reject():
        assert publish(lock, effect) is False
        assert before == (_watermark(f), f.puts, read(f.parent))

    for key, changes in cuts:
        def other(task_id):
            task = read(task_id)
            if task_id == key:
                assert lock._is_owned()
                observed.append((key, tuple(changes)))
                return task.model_copy(update=changes)
            return task

        count = len(observed)
        with patch.object(db, 'get_task', other):
            reject()
        assert len(observed) > count
    report = run_step._child_landed_terminal_report(f.org.orchestrator, read(child))
    with patch.object(run_step, '_child_landed_terminal_report',
                      return_value=report.model_copy(update={'output_summary': 'replaced'})) as replaced:
        reject()
        assert replaced.called
    with patch.object(db, 'get_callback_result_id', return_value=-1) as displaced:
        reject()
        assert displaced.called
    print('JOIN postcommit vetoes, no undo or put', f.mode, observed, 'report and id', flush=True)


def _observe_join(stack: ExitStack, f: Any, roster_threads: set) -> None:
    from dataclasses import replace
    from runtime.orchestrator import workflow_continuation as bridge

    handoff = run_step._handoff_recovery_parent
    publish = f.queue.publish_recovery
    prepare = run_step._prepare_chain_inputs
    disposition = bridge._observed_disposition
    active = threading.local()
    f.join_effects, f.join_reads = [], []

    def outside(*args, **kwargs):
        assert not f.db._lock._is_owned() and not roster_threads
        inputs = prepare(*args, **kwargs)
        if getattr(active, 'inside', False) and f.loss == 'tick-before':
            _heartbeat(f, f.children[0])
        return inputs

    # The validation worker may apply the receipt after handoff returns.
    # Later ordinary reads acquire their own roster and can load the manager
    # themselves. Only the nested receipt reads must carry it explicitly.
    apply_join = run_step._apply_recovered_join

    def applying(*args, **kwargs):
        assert not getattr(active, 'inside', False)
        active.inside = True
        try:
            return apply_join(*args, **kwargs)
        finally:
            active.inside = False

    def nested(db, value, task, **kwargs):
        if getattr(active, 'inside', False) and task and task['id'] == f.parent:
            assert db._lock._is_owned() and threading.get_ident() in roster_threads
            manager, revision = kwargs['manager']
            assert manager.name == MANAGER and revision
            f.join_reads.append((revision, tuple(value['ordinary_task_ids'])))
        return disposition(db, value, task, **kwargs)

    def on_loop(lock, effect):
        assert not roster_threads and lock is f.db._lock and not lock._is_owned()
        assert not f.queue._admission_lock._is_owned()
        if f.loss in ('tick-put', 'tick-parent'):
            _heartbeat(f, f.parent if f.loss == 'tick-parent' else f.children[0])
        before = len(f.puts)
        if f.loss == 'tick-put':
            _displaced_publications(f, publish, lock, effect)
        answer = publish(lock, effect)
        if f.loss.startswith('tick-') and not answer:
            f.errors.append(AssertionError(('missing committed join publication', f.mode, answer)))
            return answer
        pending = f.phase == 'boot' and f.loss == 'join-pending'
        assert answer and len(f.puts) == before + int(not pending), ('missing committed join publication', f.mode, answer)
        if pending:
            assert f.queue.untagged_pending('scratch', f.parent) and before == 1
        f.join_effects.extend(f.puts[before:])
        return answer

    def deliver(db, *, effect, **receipt):
        assert db is f.db and not db._lock._is_owned()
        assert effect.child == receipt['task_id'] == f.children[0] and effect.parent == f.parent
        assert f.consumptions or f.phase == 'boot'
        if f.phase == 'lose':
            return handoff(db, effect=effect, **receipt)
        if f.phase == 'boot' and f.loss in JOIN_BOOT:
            # The terminal then-leg already cleared its chain in the first
            # process. This receipt has no remaining leg or clear to repeat.
            assert effect.selected == (f.previous, 3, None, f.db.get_task(f.parent).active_fanout)
            assert not db._coding_startup_validation.reason
            return handoff(db, effect=effect, **receipt)
        if f.validation_order and (db._coding_startup_validation.reason or f.validation_order == 'race'):
            assert not f.puts and not f.join_reads and not f.join_effects
            return handoff(db, effect=effect, **receipt)
        with closing(_reader(f)) as peer:
            actual, = peer.execute('SELECT task_id,agent,recovery_session_id,accepted_result_id,state '
                                   'FROM task_completion_recoveries WHERE task_id=?', (effect.child,))
        assert actual == (effect.child, WORKER, receipt['recovery_session_id'], receipt['result_row_id'],
                          'callback_consumed')
        before = _watermark(f), list(f.puts), f.child_wake.call_count
        for stale in (dict(recovery_session_id=f.previous), dict(result_row_id=receipt['result_row_id'] - 1)):
            assert not handoff(db, effect=effect, **(receipt | stale))
        for stale in (replace(effect, parent=effect.child),
                      replace(effect, selected=(*effect.selected[:2], None, None)),
                      replace(effect, episode=('other', *effect.episode[1:]))):
            assert not handoff(db, effect=stale, **receipt)
        assert before == (_watermark(f), f.puts, f.child_wake.call_count)
        result = handoff(db, effect=effect, **receipt)
        if f.scenario == 'recovered-then' and f.loss in ('unpaid', 'prior-unpaid', 'join-sweep'):
            def earlier_member():
                # Replay only the handoff predicate, using startup's real
                # selection after the next child has finished and cleared.
                row, = db.get_consumed_task_completion_recovery_owners()
                assert row['task_id'] == effect.child != f.next_leg
                selected = tuple(row[k] for k in ('parent_sid', 'parent_step', 'parent_chain', 'parent_fanout'))
                assert selected == (f.previous, 3, None, None)
                before = _watermark(f), list(f.puts)
                handoff(db, effect=replace(effect, selected=selected), **receipt)
                assert before == (_watermark(f), f.puts), ('earlier leg published after clear', f.mode)
                assert f.stale_members == [effect.child] and f.recovery_locks == ['select', 'refused']
                print('JOIN earlier leg cannot publish after clear', f.mode, effect.child, f.next_leg, flush=True)

            f.earlier_member = earlier_member
        if f.loss.startswith('tick-') and (not result or len(f.join_effects) != 1):
            # Report on the observing side after the native callable retires.
            f.errors.append(AssertionError(('heartbeat displaced receipt', f.mode, result)))
            return result
        assert f.join_reads and len({row[0] for row in f.join_reads}) == 1
        assert any(effect.child in keys for _, keys in f.join_reads)
        if f.scenario in RECOVERED_THEN:
            after = _watermark(f), list(f.puts), f.child_wake.call_count
            assert not handoff(db, effect=effect, **receipt)
            assert after == (_watermark(f), f.puts, f.child_wake.call_count)
        print('JOIN exact receipt', actual, 'stale losers', f.join_reads, f.join_effects, flush=True)
        return result

    stack.enter_context(patch.object(run_step, '_apply_recovered_join', applying))
    stack.enter_context(patch.object(run_step, '_prepare_chain_inputs', outside))
    stack.enter_context(patch.object(bridge, '_observed_disposition', nested))
    stack.enter_context(patch.object(f.queue, 'publish_recovery', on_loop))
    stack.enter_context(patch.object(run_step, '_handoff_recovery_parent', deliver))


def _observe_return(stack: ExitStack, f: Any) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.orchestrator import workflow_continuation
    from runtime.workflows import recovery
    f.claims, f.commits, f.tails, f.closures = [], [], [], []
    f.stages, f.evaluations, f.refusals = [], [], []
    f.examinations, f.owned = [], []
    f.sized = []
    if f.phase == 'intact' and f.variant in ALLOCATIONS:
        _observe_allocation(stack, f)
    if f.phase == 'intact' and f.variant in ('inherit', 'retry-blocked', 'prior-retry', 'retry-stop'):
        _observe_retry_population(stack, f)
        if f.loss == 'join-capacity':
            _challenge_join(stack, f)
    if f.phase == 'intact' and not f.gate and (f.variant in TERMINAL_CASES or f.loss == 'none' and f.variant in (
            'combined', 'inherit', 'retry-blocked', 'absent-binding', 'sparse-binding', *INNER_MEMBERS, *STOPPED_MEMBERS)):
        _challenge_join(stack, f)
    if f.scale is not None and f.phase != 'reopen':
        _scale_observers(stack, f)
    if f.phase == 'volume' or f.scenario.startswith(('dense-', 'peer-')) and (f.phase != 'reopen' or f.veto):
        _observe_stage_queries(stack, f)
    if f.phase == 'volume':
        _observe_volume(stack, f)
    if (f.phase == 'mail' or f.scenario in UNTAGGED_REFUSALS or f.loss in ('join-prepared', 'join-sweep')
            or f.variant in SOLE):
        _observe_mail_reads(stack, f)
    if f.scenario in RECOVERED_THEN and f.phase in ('intact', 'boot'):
        advance_chain = f.db.try_advance_chain
        f.advance_results = []

        def image():
            with closing(_reader(f)) as peer:
                peer.execute('BEGIN')
                return tuple(peer.execute(sql).fetchall() for sql in (
                    'SELECT id,parent_task_id,active_chain FROM tasks ORDER BY id',
                    'SELECT * FROM workflow_task_ownership ORDER BY task_id',
                    'SELECT * FROM task_attribute_admissions ORDER BY task_id',
                    'SELECT * FROM task_attribute_value_events ORDER BY rowid',
                    'SELECT * FROM task_attachments ORDER BY rowid',
                    "SELECT id FROM audit_log WHERE action='chain_auto_advance' ORDER BY id"))

        def veto_policy(writer, args, kwargs, lost):
            before = image()
            pair = f.db.get_reviewer_agents_pair()
            displaced = pair | {'reviewer_agents': '["s3_alt"]' if pair.get('reviewer_agents') != '["s3_alt"]' else '[]'}
            with patch.object(f.db, 'get_reviewer_agents_pair', return_value=displaced) as changed:
                assert writer(*args, **kwargs) is lost
                assert changed.called
            assert not f.conn.in_transaction and image() == before and f.db.get_reviewer_agents_pair() == pair
            print('JOIN stale policy veto', writer.__name__, f.mode, flush=True)

        def try_advance(*args, **kwargs):
            if f.scenario == 'recovered-final' and not f.consumptions:
                assert kwargs['recovery_current'] is None and f.phase == 'intact'
                return advance_chain(*args, **kwargs)
            assert f.db._lock._is_owned() and not f.conn.in_transaction
            assert (f.consumptions or f.phase == 'boot') and kwargs['recovery_current']()
            if f.loss == 'tick-before':
                veto_policy(advance_chain, args, kwargs, None)
            if f.scenario in ('recovered-rollback', 'recovered-clear'):
                before = image()
                denied = []

                def deny(action, table, column, schema, trigger):
                    if action == sqlite3.SQLITE_INSERT and table == 'tasks':
                        denied.append(table)
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                f.conn.set_authorizer(deny)
                try:
                    result = advance_chain(*args, **kwargs)
                finally:
                    f.conn.set_authorizer(None)
                assert denied == ['tasks'] and result is False and not f.conn.in_transaction
                assert image() == before
                print('JOIN insert denied, peer sees original chain before clear', flush=True)
                if f.scenario == 'recovered-clear':
                    _cancel_join(f)
            else:
                if f.scenario == 'recovered-cas':
                    _cancel_join(f)
                result = advance_chain(*args, **kwargs)
            f.advance_results.append(result)
            return result

        stack.enter_context(patch.object(f.db, 'try_advance_chain', try_advance))
        f.clears = []
        clear_chain = f.db.try_clear_chain

        def clear(*args, **kwargs):
            if f.loss == 'tick-put' and kwargs.get('recovery_current'):
                veto_policy(clear_chain, args, kwargs, False)
            result = clear_chain(*args, **kwargs)
            f.clears.append(result)
            return result

        stack.enter_context(patch.object(f.db, 'try_clear_chain', clear))
    if (f.scenario == 'recovered-child' and f.phase not in ('boot', 'reopen')
            or f.scenario in RECOVERED_JOINS and f.phase != 'reopen'):
        # The native consumed-owner callback is synchronous under DB.
        # Require uninterrupted earlier roster ownership for its nested reads,
        # released before the real queue put.
        roster = workflow_continuation._source_roster
        f.recovery_locks = []
        f.stale_members = []
        roster_threads = set()
        if f.scenario in RECOVERED_JOINS:
            _observe_join(stack, f, roster_threads)

        @contextmanager
        def observed(db, task_id=None):
            initial = db._lock._is_owned()
            with roster(db, task_id) as held:
                if held and task_id == getattr(f, 'parent', None) and (f.consumptions or f.phase == 'boot'):
                    assert not initial
                    roster_threads.add(threading.get_ident())
                    try:
                        yield held
                    finally:
                        roster_threads.remove(threading.get_ident())
                else:
                    yield held

        delivery = workflow_continuation.WorkflowContinuation.ordinary_delivery

        def locked(bridge, task_id, **kwargs):
            if kwargs.get('child_id') in f.children and task_id == f.parent:
                if f.variant.startswith('ordinary-'):
                    assert not f.consumptions and kwargs.get('manager') is None
                    assert not f.db._lock._is_owned()
                else:
                    assert f.db._lock._is_owned() and threading.get_ident() in roster_threads and kwargs.get('manager') is not None
                    f.recovery_locks.append('select')
            try:
                return delivery(bridge, task_id, **kwargs)
            except ValueError as exc:
                if getattr(exc, 'code', None) == 'ordinary_stale_child':
                    f.stale_members.append(kwargs['child_id'])
                    f.recovery_locks.append('refused')
                raise

        publish = f.queue.enqueue_if_absent

        def put(slug, task_id, **kwargs):
            if f.recovery_locks == ['select'] and task_id == f.parent:
                assert not roster_threads and f.db._lock._is_owned()
                f.recovery_locks.append('put')
            elif f.recovery_locks == ['select', 'refused'] and task_id == f.parent:
                # The stale receipt ended at selection. The independent paid
                # sweep reserves before acquiring its own publication locks.
                assert f.loss == 'join-sweep' and not roster_threads and not f.db._lock._is_owned()
                f.recovery_locks.append('sweep')
            return publish(slug, task_id, **kwargs)

        stack.enter_context(patch.object(workflow_continuation, '_source_roster', observed))
        stack.enter_context(patch.object(workflow_continuation.WorkflowContinuation, 'ordinary_delivery', locked))
        stack.enter_context(patch.object(f.queue, 'enqueue_if_absent', put))
    if f.scenario in ('lineage-child', 'spent', 'later', HISTORICAL) or (
            f.variant == 'plain-prior-stop' and not (f.prior in PRIOR_FEEDBACK and f.gate)) or (
            f.phase == 'periodic' and f.scenario in TERMINAL_RETURNS):
        from runtime.orchestrator.task_pause import DeferredRootPause
        business = TaskInvocation._business_uncommitted
        f.lineage_checks = []

        def late_lineage(owner, entry, manager=None):
            if owner.metadata.get('ordinary_return') is not None and not (f.prior in PRIOR_REPEAT and f.step == 4):
                try:
                    assert f.db._lock._is_owned() and f.conn.in_transaction and manager is not None
                    _dispatch_checks(f, owner.task, manager, owner, entry, business)
                except Exception as exc:
                    f.errors.append(exc)
                    raise DeferredRootPause('private lineage check failed') from exc
            return business(owner, entry, manager)

        stack.enter_context(patch.object(TaskInvocation, '_business_uncommitted', late_lineage))
    claim = f.db._try_claim_for_step_uncommitted
    commit = TaskInvocation._commit_local
    outer = f.org.workflow_sequential_dispatch.outer_settled
    read = f.db.terminal_worktree_raw_audit
    recover = recovery.recover_owned_task

    def owned(db: Any, queue: Any, slug: str, task_id: str, **kwargs: Any) -> bool:
        result = recover(db, queue, slug, task_id, **kwargs)
        if f.variant in PAIRED_BOOT and task_id in f.targets:
            assert db is f.db and slug == 'scratch'
            f.owned.append((task_id, classify_task(db, task_id, org_slug=slug).kind, result))
        elif task_id == f.parent:
            f.owned.append((classify_task(db, task_id, org_slug=slug).kind, result))
        return result

    def examined(db: Any, task_id: str, **kwargs: Any) -> dict | None:
        value = observation(db, task_id, **kwargs)
        if value and task_id == getattr(f, 'parent', None):
            f.examinations.append((value['disposition'], value['pending'], value['has_unfinished'],
                                   value['ordinary_outstanding'], value['continuation_result_id']))
        return value

    def claimed(*args: Any, **kwargs: Any) -> bool:
        if f.phase == 'volume' and f.sized and args[0] == f.parent:
            assert f.db._lock._is_owned() and f.conn.in_transaction
            assert f.actual == ['selection', 'prepare', 'writer']
            assert tuple(f.conn.execute(*f.volumes).fetchone()) == f.volume
        won = claim(*args, **kwargs)
        if won:
            assert f.conn.in_transaction
            f.claims.append(args)
        return won

    def committed(owner: Any, ctx: Any = None) -> bool:
        measured = hasattr(f, 'stage_reads') and owner.task.id == f.parent and owner.metadata.get('ordinary_return')
        if measured:
            f.writer_start = len(f.stage_reads)
        try:
            won = commit(owner, ctx)
        finally:
            if measured:
                f.writer_end = len(f.stage_reads)
        if won:
            f.commits.append(owner)
            f.clock.append(('commit', owner.task.id, time.monotonic_ns()))
        return won

    def settled(owner: Any, **kwargs: Any) -> Any:
        f.tails.append((owner, kwargs))
        f.clock.append(('release', owner.task.id, time.monotonic_ns()))
        return outer(owner, **kwargs)

    def window(task_id: str) -> list[tuple]:
        with closing(_reader(f)) as reader:
            return reader.execute('SELECT id,coalesce(length(CAST(payload AS BLOB)),0) FROM audit_log '
                                  'WHERE task_id=? ORDER BY id DESC LIMIT 65', (task_id,)).fetchall()

    def closure(task_id: str) -> list[dict]:
        if task_id != getattr(f, 'parent', None):
            return read(task_id)
        before = window(task_id)
        observed = []
        factory = f.conn.row_factory

        def observe(cursor: sqlite3.Cursor, values: tuple) -> Any:
            if tuple(item[0] for item in cursor.description) == ('id', 'payload_bytes'):
                observed.append(values)
            return factory(cursor, values) if factory else values

        # The real reader owns the connection lock throughout this call.
        assert f.db._lock._is_owned()
        f.conn.row_factory = observe
        try:
            return read(task_id)
        except ValueError as error:
            f.closures.append((before, observed, window(task_id), str(error)))
            raise
        finally:
            f.conn.row_factory = factory

    advance = f.db._advance_v2_attempt_stage_uncommitted
    evaluation = f.db.get_authenticated_authority_policy_v2_consumed_evaluation
    refuse = f.db.finalize_authority_policy_v2_attempt_refusal

    def stage(attempt: Any, new_stage: str) -> None:
        advance(attempt, new_stage)
        f.stages.append((attempt.result_id, new_stage))

    def evaluated(**kwargs: Any) -> Any:
        result = evaluation(**kwargs)
        f.evaluations.append((kwargs, result))
        return result

    def refused(**kwargs: Any) -> Any:
        result = refuse(**kwargs)
        f.refusals.append(result)
        return result

    stack.enter_context(patch.object(f.db, '_try_claim_for_step_uncommitted', claimed))
    stack.enter_context(patch.object(workflow_continuation, 'observation', examined))
    if f.phase == 'boot':
        stack.enter_context(patch.object(recovery, 'recover_owned_task', owned))
    stack.enter_context(patch.object(TaskInvocation, '_commit_local', committed))
    stack.enter_context(patch.object(f.org.workflow_sequential_dispatch, 'outer_settled', settled))
    stack.enter_context(patch.object(f.db, 'terminal_worktree_raw_audit', closure))
    stack.enter_context(patch.object(f.db, '_advance_v2_attempt_stage_uncommitted', stage))
    stack.enter_context(patch.object(f.db, 'get_authenticated_authority_policy_v2_consumed_evaluation', evaluated))
    stack.enter_context(patch.object(f.db, 'finalize_authority_policy_v2_attempt_refusal', refused))
    orch = f.org.orchestrator
    f.notified = stack.enter_context(patch.object(orch, 'notify_escalated', wraps=orch.notify_escalated))
    f.followup = stack.enter_context(patch.object(run_step, '_maybe_post_thread_escalation',
                                                 wraps=run_step._maybe_post_thread_escalation))
    f.consume = stack.enter_context(patch.object(run_step, '_consume_completion_report_body',
                                                wraps=run_step._consume_completion_report_body))
    f.batch = stack.enter_context(patch.object(run_step, '_root_worktree_batch', wraps=run_step._root_worktree_batch))


def _instrument(stack: ExitStack, shell: dict, f: Any) -> None:
    loop = asyncio.get_running_loop()
    queue = f.queue
    get, consume, put = queue._queue.get, queue._consume, queue._queue._put
    delegate = f.db.try_delegate
    snapshot = sequential_initiator.snapshot_delivery
    f.permits = asyncio.Semaphore(0)
    f.retired = asyncio.Queue()
    f.errors = []
    f.takes = []
    f.puts = []
    f.deliveries = []
    f.drop = False
    f.inputs, f.handles, f.pages = [], {}, {}
    f.clock = []
    f.launches = []
    f.returns = []
    f.consumptions = []
    consume_recovery = f.db.consume_accepted_completed_task_completion_recovery

    def observe_recovery(**kwargs: Any) -> bool:
        child = kwargs['task_id']
        before = _child_snapshot(shell, f, child, 'entry')
        changed = consume_recovery(**kwargs)
        after = _child_snapshot(shell, f, child, 'exit')
        f.consumptions.append((kwargs, before, changed, after))
        return changed

    stack.enter_context(patch.object(f.db, 'consume_accepted_completed_task_completion_recovery', observe_recovery))
    if f.mode == 'resume':
        fence = f.db.handoff_consumed_task_completion_recovery_parent_effect

        def tick_before_legacy(**kwargs: Any) -> bool:
            assert classify_task(f.db, f.parent, org_slug=f.org.slug).kind == 'legacy'
            _heartbeat(f, kwargs['task_id'])
            before = len(f.puts)
            result = fence(**kwargs)
            if not result or f.puts[before:] != [f.parent]:
                f.errors.append(AssertionError('legacy tick lost parent wake'))
            return result

        stack.enter_context(patch.object(f.db, 'handoff_consumed_task_completion_recovery_parent_effect',
                                         tick_before_legacy))
    if f.mode == 'resume' or f.mode not in (*RECOVERY_CASES, 'linked'):
        _observe_return(stack, f)
        if f.phase in ('intact', 'old-join', 'park-b', 'resume-b', 'job-loss') and f.prior in PRIOR_FEEDBACK:
            _observe_feedback(stack, f)

    async def gated_get() -> tuple:
        await f.permits.acquire()
        return observe_take(await get())

    def observe_take(item: tuple) -> tuple:
        f.clock.append(('take', item[1], time.monotonic_ns()))
        f.takes.append(item[1])
        if f.drop and f.scenario in ('paused-capacity', HISTORICAL) and item[1] != f.parent:
            f.lost_child = item
        delivery = (item[2] or {}).get('ordinary_return')
        if delivery is not None:
            assert item[1] == f.parent
            assert not queue.ordinary_pending(item[0], item[1], delivery)
            f.deliveries.append(delivery)
            print('DELIVERY', f.mode, 'repair', delivery.repair, 'N/S/R', delivery.identity[6:9],
                  'child', delivery.identity[11][0], 'generation', delivery.identity[12], flush=True)
        return item

    f.observe_take = observe_take

    def trace_put(item: tuple) -> None:
        put(item)
        f.clock.append(('put', item[1], time.monotonic_ns()))
        f.puts.append(item[1])
        if f.gate.startswith('tagged-put-') and hasattr(f, 'published') and item[1] == f.parent:
            assert item[2]['ordinary_return'] is f.published and f.put_order == ['registered', 'callback']
            f.put_order.append('put')

    async def dispatch(dispatcher: Any, item: tuple) -> None:
        if hasattr(f, 'held_peer') and item[1] == f.children[0]:
            f.peer_taken.set()
            await asyncio.wait_for(f.held_peer.wait(), 45)
        if f.scenario == 'recovered-child' and f.phase == 'boot' and len(f.takes) == 1:
            # The repair is no longer pending. Let the original consumed-child
            # publisher finish before this worker can claim the manager.
            try:
                await f.startup.aclose()
            except Exception as exc:
                f.errors.append(exc)
        if f.drop:
            # A single lost handoff, strictly after tracked removal and before
            # native submission. Never replace the lost item from the fixture.
            f.drop = False
            f.dropped = (item[:2], dict(queue._pending_counts), queue._queue.qsize(),
                         len(queue._admission_reservations), len(queue._native_publication_puts))
            queue._queue.task_done()
        else:
            await consume(dispatcher, item)
        if hasattr(f, 'held_work') and (item[1] == f.parent or f.gate.startswith('tagged-put-')):
            f.allow_work.set()
            await asyncio.wait_for(asyncio.shield(f.held_work.task), 20)
            assert f.held_work.tick_returned and not f.held_work.failures
        if f.prior == 'wait-delayed' and (item[2] or {}).get('triggering_job_id') == 'JOB-201':
            assert item is f.notices['JOB-201'].item
            f.inert.set()
        else:
            f.retired.put_nowait(item[1])

    def spawn(*args: Any, **kwargs: Any) -> Any:
        if f.scenario == 'spent':
            _failed_spawn(f, delegate, args, kwargs)
        if f.prior in PRIOR_ALIASES and args[0] == getattr(f, 'sibling', None):
            if f.prior == 'aliases-between':
                _rename_unused(f)
            if f.prior != 'aliases-current':
                from runtime.task_attributes import AttributeValidationError
                targets = kwargs['attribute_targets']
                assert len(targets) == 1 and targets[0][0] == 'attributes'
                assert list(targets[0][1].items()) == list(f.bound_posts[0]['decision']['attributes'].items())
                before = _allocation_rows(f)
                try:
                    delegate(*args, **kwargs)
                except AttributeValidationError as exc:
                    assert str(exc) == "{'attributes.prior': ['unknown_key']}"
                    assert not f.db.in_transaction and _allocation_rows(f) == before
                    assert f.db.get_task_attribute_definition(f.alias_id)['first_used_at'] is None
                    print('HISTORY initial rollback', f.mode, targets, exc, flush=True)
                    raise
                raise AssertionError('stale spelling admitted')
        if f.prior in PRIOR_LOOKUPS and args[0] == f.parent:
            owner, factory = args
            turn = kwargs['expected_claim'].step
            assert turn == (5 if hasattr(f, 'fourth') else 4) and callable(factory)

            def allocating() -> Any:
                child = factory()
                assert f.db.in_transaction and f.db._lock._is_owned()
                with closing(_reader(f)) as peer:
                    population = f.before_ids + ([f.fourth] if turn == 5 else [])
                    assert [k for k, in peer.execute('SELECT id FROM tasks ORDER BY rowid')] == population
                    assert child.id not in population
                    worker = peer.execute("SELECT assigned_agent FROM tasks WHERE parent_task_id=? AND "
                        "status IN ('completed','failed') ORDER BY created_at,id LIMIT 1", (owner,)).fetchone()
                    delta = int(bool(worker) and worker[0] == child.assigned_agent != MANAGER)
                    cap = kwargs['revision_cap']
                    assert kwargs['revision_delta'] == delta
                    assert not delta or cap <= 0 or kwargs['expected_claim'].revision < cap
                assert (child.id == f.target) == (turn == 4 and f.prior in ('retry-next', 'retry-repeat'))
                return child

            args = owner, allocating
        outcome = delegate(*args, **kwargs)
        if f.scenario == 'spent':
            from runtime.infrastructure.db.tasks import LostClaim
            before = _watermark(f)
            assert isinstance(delegate(*args, **kwargs), LostClaim)
            assert _watermark(f) == before
        assert isinstance(outcome, Committed)
        if f.variant in ('manager-child', 'superseded', *MANAGER_FAILURES) or (
                f.prior in PRIOR_DISPLAY and kwargs['expected_claim'].task_id != f.parent):
            assert kwargs['expected_claim'].task_id == f.sibling
            f.inner, = outcome.child_ids
            if f.prior in PRIOR_MIDDLE and kwargs['expected_claim'].step == 2:
                assert not kwargs['active_chain_json']
                f.middle = f.inner
            elif f.prior in PRIOR_CLEARS:
                f.triggers.append(f.inner)
            if f.prior == 'aliases-current':
                assert f.db.get_task_attribute_definition(f.alias_id)['first_used_at']
                with closing(_reader(f)) as peer:
                    assert peer.execute('SELECT definition_id,definition_version,value_json FROM '
                        'task_attribute_initial_values WHERE task_id=?', (f.inner,)).fetchall() == [
                            (f.alias_id, 2, '"two"')]
                print('HISTORY current spelling admitted v2', f.inner, flush=True)
            return outcome
        f.children.extend(outcome.child_ids)
        if f.prior in PRIOR_LOOKUPS and args[0] == f.parent:
            assert f.db.get_task(f.parent).revision_count == kwargs['expected_claim'].revision + kwargs['revision_delta']
        if (f.variant in ('prior-retry', 'retry-stop') or f.prior == 'failed') and kwargs['expected_claim'].step == 4:
            key, = outcome.child_ids
            claim = kwargs['expected_claim']
            retry = f.db.get_task(key)
            assert retry.revisit_of_task_id == f.older and retry.assigned_agent == WORKER
            revisions = claim.revision, kwargs['revision_delta'], f.db.get_task(f.parent).revision_count
            assert revisions == (0, 0, 0)
            with closing(_reader(f)) as peer:
                first, = peer.execute("SELECT id FROM tasks WHERE parent_task_id=? AND status IN ('completed','failed') "
                                      "ORDER BY created_at,id LIMIT 1", (f.parent,)).fetchone()
                assert first != f.older
            print('RETRY after structural carrier', f.mode, first, f.older, key, revisions, flush=True)
        if f.scenario in FAILED_CHILDREN or f.scenario in ('lineage-child', 'spent', 'later'):
            key, = outcome.child_ids
            claim = kwargs['expected_claim']
            with closing(_reader(f)) as reader:
                reader.execute('BEGIN')
                identity, = reader.execute('SELECT assigned_agent,current_session_id,orchestration_step_count,'
                    'block_kind,note,revision_count FROM tasks WHERE id=?', (f.parent,))
                assert identity == (MANAGER, claim.current_session_id, claim.step, 'delegated',
                                    f'Delegated to {WORKER} (child={key})', claim.revision + kwargs['revision_delta'])
                child, = reader.execute('SELECT parent_task_id,status,revisit_of_task_id FROM tasks WHERE id=?', (key,))
                prior = f.remote if f.scenario == 'lineage-child' else getattr(f, 'failed_child', None)
                assert child == (f.parent, 'pending', prior)
                # The capped fixture alone delegates before Start. Otherwise
                # the finished structural carrier precedes the ordinary worker.
                if f.scenario == 'later':
                    first, = reader.execute("SELECT id,assigned_agent FROM tasks WHERE parent_task_id=? "
                        "AND status IN ('completed','failed') ORDER BY created_at,id LIMIT 1", (f.parent,))
                    f.first_child = first
                    f.revisions = (claim.revision, kwargs['revision_delta'], identity[-1])
                else:
                    assert kwargs['revision_delta'] == int(f.scenario == 'capped-child' and len(f.children) == 2)
                if f.scenario in ('spent', 'later') and len(f.children) == 1:
                    assert reader.execute('SELECT spending_result_id,decision_state FROM '
                        'authority_policy_v2_continue_envelopes').fetchall() == [(claim.result_row_id, 'claimed')]
                    f.spawn = claim.result_row_id, key
                print('SPAWN committed', f.mode, claim.step, claim.result_row_id, key,
                      'revision', claim.revision, identity[-1], 'cap', kwargs['revision_cap'], flush=True)
        return outcome

    def observe_snapshot(conn: Any, parent: str, agent: str, sid: str, **kwargs: Any) -> Any:
        assert conn.in_transaction
        result = snapshot(conn, parent, agent, sid, **kwargs)
        f.snapshots.append(sid)
        f.pages[sid] = result
        return result

    def provider(cmd: Any, workspace: Path, session_id: str, timeout_seconds: int, **kwargs: Any) -> ExecutorResult:
        from runtime.adapters.codex import CodexAdapter
        from runtime.orchestrator.executors import CodexExecutor
        try:
            task, agent = f.org.sessions.get_by_session(session_id)
            f.inputs.append((task, agent, session_id))
            f.clock.append(('executor', task, time.monotonic_ns()))
            if hasattr(f, 'views') and task == f.parent:
                f.sampling = False
            handle = kwargs['running'].process
            f.handles[session_id] = handle
            assert Path(cmd[0]) == Path(os.environ['HAPPYRANCH_DAEMON_HOME']) / 'private-codex'
            assert handle.poll() is None
            if task == getattr(f, 'target', None) and f.prior in (*PRIOR_EXTERNAL, 'retry-earlier'):
                assert agent == 's3_alt' and f.db.get_task(task).current_session_id == session_id
                if f.prior in PRIOR_EXTERNAL:
                    loop.call_soon_threadsafe(f.target_live.set)
                    assert f.target_release.wait(30)
                    if f.prior in PRIOR_SAVED:
                        asyncio.run_coroutine_threadsafe(
                            _callback(shell, f, session_id, kwargs['input_text']), loop).result(timeout=20)
                        assert f.entries[-1][:3] == ('external', task, session_id)
                        assert f.feedback_writes[0] < f.entries[-1][3]
                return ExecutorResult(success=False, duration_seconds=1, session_id=session_id, returncode=7,
                                      provider_launched=True)
            if task == getattr(f, 'sibling', None) and f.prior in PRIOR_WAITS:
                _wait_input(f, kwargs['input_text'], session_id)
            if (f.variant in NO_POST or f.prior in PRIOR_DISPLAY and f.prior not in PRIOR_CANCEL) and task == getattr(f, 'sibling', None) and (
                    f.variant == 'manager-first-rc' or f.prior == 'absent' or
                    f.db.get_task(task).orchestration_step_count == 2 + PRIOR_WAITS.get(f.prior, 0) + {'two-clears': 1, 'middle-child': 2, 'middle-wait': 2}.get(f.prior, 0)):
                assert agent == MANAGER and load_session_policy_binding(db=f.db, task_id=task, agent_name=agent,
                                                                       session_id=session_id)['mode'] == 'v2'
                return ExecutorResult(success=False, duration_seconds=1, session_id=session_id, returncode=7,
                                      provider_launched=True)
            if f.scenario == 'executor-child' and task == getattr(f, 'failed_child', None):
                return ExecutorResult(success=False, duration_seconds=1, session_id=session_id, returncode=7,
                                      provider_launched=True)
            linked = f.mode == 'linked'
            recovered = (f.scenario in ('recovered-child', *RECOVERED_JOINS, *PRECLAIM, *PRECLAIM_RACES)
                         and task in f.children and not f.variant.startswith('ordinary-'))
            worker = recovered or f.phase == 'ordinary' and (task in f.children or linked)
            recovery = f.org.sessions.is_recovery_session(task, agent, session_id)
            usage = None
            if worker:
                dispatch = kwargs['task_dispatch']
                assert dispatch.profile.kind == 'builtin' and type(dispatch.executor) is CodexExecutor
                assert type(dispatch.adapter) is CodexAdapter and dispatch.profile.name == 'codex'
                process = kwargs['running'].process
                assert tuple(process.args) == tuple(cmd) == dispatch.argv
                assert Path(cmd[0]) == Path(os.environ['HAPPYRANCH_DAEMON_HOME']) / 'private-codex'
                assert cmd[1] == 'exec' and 'gpt-5-target' in cmd
                selection = 'qa-private' if f.mode in RECOVERY_CASES else None
                assert dispatch.selection.requested_model_provider == selection
                assert [v for v in cmd if v.startswith('model_provider=')] == (
                    ['model_provider="qa-private"'] if selection else [])
                f.processes.append(process)
                f.launches.append(session_id)
                usage = shell['usage_supply'](f, task, agent, session_id, 'H' if recovery else 'F',
                    purpose='unattributed' if recovery else 'manager_decision' if linked else 'worker_execution',
                    thread='THR-private' if linked else None)
                if recovery:
                    assert cmd[1:4] == ['exec', 'resume', f.provider_id]
                    assert (recovered or f.mode in ('resume', 'pause')) and f.origin != session_id
                    print('A7 attempts at recovery', f.mode, len(f.attempts), flush=True)
                    assert len(f.attempts) == 1 and f.db.get_task(task).orchestration_step_count == f.child_step
                    if f.mode == 'pause':
                        assert session_id == f.reserved
                    with shell['usage_reader'](f) as reader:
                        claim, = reader.execute('SELECT origin_session_id,recovery_session_id,provider_session_id,'
                            'claimed_at,expires_at,state,accepted_result_id FROM task_completion_recoveries WHERE task_id=?',
                            (task,))
                        assert claim[:3] == (f.origin, session_id, f.provider_id) and claim[5:] == ('claimed', None)
                        assert (datetime.fromisoformat(claim[4]) - datetime.fromisoformat(claim[3])).total_seconds() == 120
                    if f.scenario == 'recovered-child':
                        # Probe both stale writers against the genuine claimed image.
                        before = _watermark(f)
                        current = f.db.get_task(task)
                        assert current.current_session_id == session_id
                        assert run_step._refuse_recovery(f.org.orchestrator, current, agent, f.returns[0],
                            None, None, 'executor or provider changed') is None
                        assert not f.db.admit_task_completion_callback(task_id=task, agent=agent,
                            session_id=f.origin, output_summary='Late original', confidence_score=80)
                        assert _watermark(f) == before and f.db.get_task(task) == current
                        with closing(_reader(f)) as peer:
                            assert peer.execute('SELECT origin_session_id,recovery_session_id,provider_session_id,'
                                'claimed_at,expires_at,state,accepted_result_id FROM task_completion_recoveries '
                                'WHERE task_id=?', (task,)).fetchall() == [tuple(claim)]
                        print('PRECLAIM genuine claim wins against both late writers', task, session_id, flush=True)
                elif recovered or f.mode in RECOVERY_CASES:
                    assert not hasattr(f, 'origin') and 'resume' not in cmd
                    f.origin = session_id
                    f.child_step = f.db.get_task(task).orchestration_step_count
                    original = ExecutorResult(success=True, duration_seconds=7, session_id=session_id,
                        agent_session_id=f.provider_id, returncode=0, token_usage=usage,
                        provider_launched=f.mode != 'unlaunched')
                    f.returns.append(original)
                    return original
            pending = asyncio.run_coroutine_threadsafe(
                _callback(shell, f, session_id, kwargs['input_text']), loop)
            pending.result(timeout=20)
            if recovery:
                f.accepted = _child_snapshot(shell, f, task, 'accepted')
                with shell['usage_reader'](f) as reader:
                    assert reader.execute('SELECT state,accepted_result_id FROM task_completion_recoveries '
                        'WHERE recovery_session_id=?', (session_id,)).fetchone() == ('callback_accepted', f.entries[-1][3])
        except BaseException as exc:
            f.errors.append(exc)
            raise
        return ExecutorResult(success=True, duration_seconds=0, session_id=session_id, returncode=0,
                              token_usage=usage, provider_launched=worker)

    stack.enter_context(shell['usage_watch'](f))
    stack.enter_context(patch.object(queue._queue, 'get', gated_get))
    stack.enter_context(patch.object(queue._queue, '_put', trace_put))
    stack.enter_context(patch.object(queue, '_consume', dispatch))
    stack.enter_context(patch.object(f.db, 'try_delegate', spawn))
    stack.enter_context(patch.object(sequential_initiator, 'snapshot_delivery', observe_snapshot))
    stack.enter_context(patch('runtime.orchestrator.executors._run_command', provider))
    f.child_wake = stack.enter_context(patch.object(run_step, '_enqueue_parent_if_waiting',
        wraps=run_step._enqueue_parent_if_waiting))
    f.publish = stack.enter_context(patch.object(run_step, '_enqueue_task_generation_aware',
        wraps=run_step._enqueue_task_generation_aware))
    continuation = f.org.orchestrator._workflow_continuation
    if f.scenario in ('retry-child', 'lineage-child', 'spent', 'later'):
        context = continuation.prompt_context
        page = sequential_initiator.delivered_page
        f.builds, f.reads = [], []

        def read(conn, task_id, principal, session_id):
            f.reads.append((task_id, principal, session_id))
            return page(conn, task_id, principal, session_id)

        def build(task, **kwargs):
            start = len(f.reads)
            with closing(_reader(f)) as reader:
                state, = reader.execute('SELECT status,current_session_id FROM tasks WHERE id=?', (task.id,))
            text = context(task, **kwargs)
            if task.id == f.parent and task.status == 'pending' and task.current_session_id:
                f.builds.append((task.current_session_id, state, f.reads[start:], text))
            return text

        stack.enter_context(patch.object(sequential_initiator, 'delivered_page', read))
        stack.enter_context(patch.object(continuation, 'prompt_context', build))
    wake = continuation.wake
    f.wake_reads = []

    def observed_wake(task_id: str, **kwargs: Any) -> bool | None:
        before = len(getattr(f, 'examinations', ()))
        answer = wake(task_id, **kwargs)
        if task_id == getattr(f, 'parent', None) and hasattr(f, 'examinations'):
            f.wake_reads.append((answer, f.examinations[before:]))
        return answer

    f.wake = stack.enter_context(patch.object(continuation, 'wake', wraps=observed_wake))


def _idle(f: Any) -> None:
    f.queue.assert_native_idle()
    assert not f.queue._admission_reservations and not f.queue._native_publication_puts
    assert not f.org.sessions.iter_active()
    assert not f.db._task_pause_store._live


async def _advance(f: Any, action: str, *, drop: bool = False) -> None:
    queue = f.queue
    if f.variant in PAIRED_BOOT and f.phase == 'boot':
        assert action == 'done' and f.pair[len(f.takes)][0] == f.parent
        assert list(queue._queue._queue) == [('scratch', key, None) for key in f.targets[len(f.takes):]]
    elif f.variant == 'legacy-joint' and action == 'inner' and f.inner == f.joint_trigger:
        assert list(queue._queue._queue) == [('scratch', f.inner, None), ('scratch', f.members[1], None)]
    else:
        assert queue._queue.qsize() == 1, (action, f.puts, f.takes)
    before = len(f.entries)
    f.drop = drop
    if f.scale is not None:
        f.clock.append(('permit', queue._queue._queue[0][1], time.monotonic_ns()))
    f.permits.release()
    task_id = await asyncio.wait_for(f.retired.get(), 45)
    if f.variant in TERMINAL_CASES and action == 'done' and len(f.entries) == before:
        taken, _, puts = f.original
        assert task_id == f.parent and (*taken, task_id) == tuple(f.takes) == puts == tuple(f.puts)
        _no_entry(f, *f.before_original)
        assert not f.queue._pending_counts and len(f.deliveries) == int(f.variant in ('prior-retry', 'retry-stop') or f.prior in PRIOR_REPEAT and f.step == 5)
        with closing(_reader(f)) as peer:
            assert peer.execute("SELECT id FROM audit_log WHERE task_id=? AND (action='fanout_join' OR "
                "(action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'))",
                (task_id,)).fetchall() == ([(f.old_join,)] if hasattr(f, 'old_join') else [])
        print('ORIGINAL take retired without claim or debit', f.mode, task_id, f.step, flush=True)
        if f.prior in PRIOR_CHANGED:
            assert f.db.get_task(task_id).status == 'in_progress' and f.actions == ['done']
            print('HISTORY missing done after intact take', task_id, f.step, flush=True)
    if f.errors:
        raise f.errors[0]
    _idle(f)
    if len(f.entries) != before + int(not drop):
        task = f.db.get_task(task_id)
        print('UNEXPECTED retirement', action, task.status, task.orchestration_step_count,
              'inputs', len(f.inputs), 'results', len(f.entries), flush=True)
        for event in f.db.get_audit_logs(task_id):
            if event['action'] == 'task_native_launch_boundary' and event['payload']['kind'] == 'refused':
                print('REFUSED', event['payload']['disposition'], event['payload']['first_cause'],
                      event['payload']['refusal'], flush=True)
    assert len(f.entries) == before + int(not drop), (action, task_id, f.db.get_task(task_id).status)
    if drop:
        assert task_id == f.parent
        assert f.dropped == (('scratch', f.parent), {}, 0, 0, 0)
        return
    actual, owner, sid, result_id = f.entries[-1]
    assert (actual, owner) == (action, task_id)
    if action in OUTCOMES:
        visit, = f.conn.execute('SELECT id,state,result_id FROM workflow_seq_visits WHERE task_id=?', (task_id,))
        assert tuple(visit)[1:] == ('completed', result_id)
        evidence = {row[0]: json.loads(row[1]) for row in f.conn.execute(
            'SELECT kind,evidence_bytes FROM workflow_seq_evidence WHERE visit_id=?', (visit[0],))}
        outer, terminal = evidence['outer'], evidence['terminal']
        assert outer['positive'] and outer['close_removed'] and outer['release_removed']
        assert terminal['receipt']['quiescent'] and terminal['classification'] == 'success'
        assert outer['invocation_id'] == terminal['invocation_id']
        assert outer['session_id'] == terminal['session_id'] == sid


async def _retired(f: Any) -> list[dict]:
    await asyncio.wait_for(f.queue._queue.join(), 5)
    _idle(f)
    assert not f.queue._pending_counts and not f.queue._queue.qsize()
    assert not getattr(f.queue, '_pending_deliveries', {})
    assert f.puts == f.takes, (f.puts, f.takes)
    # A retired worker and an empty live tracker can still leave a durable
    # unknown after outer cleanup. Require the original producers to be clear.
    with f.db.coherent_read_view() as conn:
        control = f.db._task_pause_store.row_uncommitted(getattr(f, 'outer', f.parent))
        assert control is not None
        entries = control['journal']['entries']
        retained = [(entry['task_id'], entry['phase']) for entry in entries]
        rows, size = conn.execute(
            'SELECT count(*),sum(length(CAST(payload AS BLOB))) FROM audit_log WHERE task_id=?',
            (f.parent,)).fetchone()
        if retained:
            print('Root audit counts', dict(conn.execute(
                'SELECT action,count(*) FROM audit_log WHERE task_id=? GROUP BY action',
                (f.parent,)).fetchall()), flush=True)
    print('DRAIN', f.phase, 'root audit rows/bytes', rows, size, 'retained', retained, flush=True)
    return entries


async def _drained(f: Any) -> None:
    assert not await _retired(f)


def _settled(f: Any, sid: str, *, retained: bool = False) -> dict:
    (invocation, tail), = [item for item in f.tails if item[0].session_id == sid]
    assert invocation.admitted and not invocation.unsettled
    assert f.handles[sid].poll() is not None
    capture = invocation.native_terminal_capture
    assert capture['cleanup_error'] is None
    receipt = capture['receipt']
    assert receipt['quiescent'] and receipt['backend'] != 'passthrough' and not receipt['survivors']
    assert receipt['cleanup_status'] != 'incomplete'
    close, release = tail['close_disposition'], tail['release_disposition']
    assert close['invocation'] == tail['native_entry']
    assert close['invocation']['id'] == release['owner_id'] == invocation.identity
    assert release['session_id'] == sid and release['task_id'] == invocation.task.id
    assert release['possible_launch'] and release['quiescent'] and not release['owner_live']
    assert tail['failed'] is release['cleanup_failed'] is retained
    assert close['removed'] is release['removed'] is (not retained)
    assert tail['cleanup'].kind == ('unknown' if retained else 'safe')
    if not retained:
        assert tail['native_entry']['phase'] == 'result_processing'
        assert invocation.identity not in f.org.orchestrator._team_moves._reservations
    return tail


async def _retained_done(f: Any, sid: str) -> None:
    if f.variant in PAIRED_BOOT and f.parent == f.targets[0]:
        _idle(f)
        assert f.takes == f.targets[:1] and f.puts == f.targets
        assert list(f.queue._queue._queue) == [('scratch', f.targets[1], None)]
        assert f.queue.untagged_pending('scratch', f.targets[1])
        entry, = _watermark(f)['journal']
    else:
        entry, = await _retired(f)
    tail = _settled(f, sid, retained=True)
    assert entry == tail['native_entry']
    assert (entry['task_id'], entry['agent'], entry['session_id'], entry['owner'], entry['phase']) == (
        f.parent, MANAGER, sid, 'ordinary', 'unknown')
    assert entry['context']['execution_unknown'] and entry['context']['producer_settled']
    assert entry['fingerprint']['session_id'] == f.previous and entry['fingerprint']['count'] == f.step
    cleanup = tail['cleanup']
    assert cleanup.reason == 'cleanup_or_report_unsettled' and not cleanup.receipts and not cleanup.processes
    assert any(cleanup.reason in line for line in entry['context']['cleanup']['suffix_lines'])
    assert entry['id'] in f.org.orchestrator._team_moves._reservations
    before, actual, after, reason = f.closures[-1]
    assert len(f.closures) == (len(f.takes) if f.variant in PAIRED_BOOT else 1)
    assert reason == 'prior_audit_closure_incomplete'
    assert before == actual == after and len(actual) == 65 and sum(size for _, size in actual) <= 262144
    # A losing worker may retire after the winner with an empty batch.
    transition, = (f.winning_batch if f.phase == 'collision' or f.loss == 'join-taken' else f.batch.call_args).args[1]
    assert transition.attempted and transition.writer == '_complete'
    assert transition.before['status'] == 'in_progress' and transition.after['status'] == 'completed'
    for row in (transition.before, transition.after):
        assert row['parent_task_id'] is None and row['created_at'] == transition.before['created_at']
        assert (row['id'], row['assigned_agent'], row['current_session_id'], row['orchestration_step_count']) == (
            f.parent, MANAGER, sid, f.step + 1)
    assert not any(r['action'].startswith('root_worktree_reconciliation_') for r in f.db.get_audit_logs(f.parent))
    print('D applied, retained UNKNOWN', len(actual), sum(size for _, size in actual), reason, flush=True)


def _escalated(f: Any, sid: str, result_id: int) -> None:
    tail = _settled(f, sid)
    assert not f.closures and tail['cleanup'].reason == 'no_action'
    batch = f.winning_batch if f.phase == 'collision' else f.batch.call_args
    assert not batch.args[1] and f.org.orchestrator._notifier is None
    f.notified.assert_called_once_with(task_id=f.parent, agent=MANAGER, reason=QUESTION, last_summary=ANSWER)
    audit_id, result = f.followup.call_args.kwargs['proof']
    f.followup.assert_called_once_with(f.org.orchestrator, f.parent, reason=QUESTION, proof=(audit_id, result))
    with closing(_reader(f)) as reader:
        assert reader.execute("SELECT id FROM audit_log WHERE task_id=? AND agent=? AND action='escalation'",
                              (f.parent, MANAGER)).fetchall() == [(audit_id,)]
        assert (result['id'], result['session_id'], result['output_summary']) == (result_id, sid, ANSWER)
        decision = json.loads(result['decision_json'])
        assert decision['escalation'] == ESCALATION and decision['reason'] == QUESTION
    stages = ['claimed', 'claim_audited', 'evaluated', 'evaluation_audited', 'consumed', 'consumed_audited']
    assert [s for rid, s in f.stages if rid == result_id] == stages
    (request, proof), = [(req, value) for req, value in f.evaluations if req['result_id'] == result_id]
    assert (proof.root_task_id, proof.manager_agent, proof.manager_session_id, proof.result_id) == (
        f.parent, MANAGER, sid, result_id)
    assert proof.outcome == 'escalate_applies' and proof.diagnostic_code is None
    assert json.loads(proof.what_to_escalate_json) == f.assessment['what_to_escalate']
    assert json.loads(proof.what_not_to_escalate_json) == f.assessment['what_not_to_escalate']
    outcome, = [item for item in f.refusals if item.attempt_id == proof.attempt_id]
    assert (outcome.status, outcome.task_disposition, outcome.refusal_code) == (
        'refused', 'escalated', 'policy_no_continue')
    assert proof.attempt_id not in f.db._v2_live_attempt_owners
    with closing(_reader(f)) as reader:
        row, = reader.execute('SELECT stage,finalization_state,refusal_code,binding_id,origin_boot_id,owner_attempt_id '
            'FROM authority_policy_v2_attempts WHERE result_id=? AND attempt_id=?', (result_id, proof.attempt_id))
        assert row == ('consumed_audited', 'refused', 'policy_no_continue', proof.binding_id,
                       request['origin_boot_id'], request['owner_attempt_id'])
        joined, = reader.execute('SELECT p.permission_surface_digest,e.outcome,e.diagnostic_code FROM '
            'authority_policy_v2_candidates c JOIN authority_policy_v2_pins p USING(candidate_id,claim_key,attempt_id,'
            'result_id,binding_id) JOIN authority_policy_v2_evaluations e USING(candidate_id,claim_key,attempt_id,'
            'result_id,binding_id) WHERE c.candidate_id=? AND c.result_id=?', (proof.candidate_id, result_id))
        assert joined[0] and joined[1:] == ('escalate_applies', None)
        assert [r[0] for r in reader.execute('SELECT event FROM authority_policy_v2_candidate_audit '
            'WHERE result_id=? AND candidate_id=? ORDER BY id', (result_id, proof.candidate_id))] == [
                'claimed', 'evaluated', 'consumed', 'refused']
        audits = [json.loads(r[0]) for r in reader.execute(
            "SELECT payload FROM audit_log WHERE action='authority_policy_v2_result_stage' ORDER BY id")]
        assert [a['stage'] for a in audits if a['attempt_id'] == proof.attempt_id] == [
            'admitted', 'claim_audited', 'evaluation_audited', 'consumed_audited', 'refused']
        if f.scenario in ('spent', 'later'):
            _applied_receipt(f, reader)
        else:
            assert not reader.execute('SELECT 1 FROM authority_policy_v2_root_dispatch').fetchone()
        assert not reader.execute('SELECT 1 FROM jobs').fetchone()
    print('E applied, policy_no_continue, release removed', result_id, flush=True)


def _prior_steps(f: Any, prompt: str) -> None:
    with closing(_reader(f)) as reader:
        children = reader.execute('SELECT id,assigned_agent,brief,status,revisit_of_task_id,note FROM tasks '
                                  'WHERE parent_task_id=? ORDER BY created_at,id', (f.parent,)).fetchall()
        position = -1
        for i, (key, agent, brief, status, prior, note) in enumerate(children, 1):
            result = reader.execute('SELECT verdict FROM task_results WHERE task_id=? ORDER BY id DESC LIMIT 1',
                                    (key,)).fetchone()
            verdict = result[0] if result and result[0] else '(none)'
            expected = (f'**Step {i}** [{agent or "unknown"}] delegate [{key}]: {brief[:100]} -- '
                        f'task_id={key}; status={status}; verdict={verdict}; revisit_of_task_id={prior or "(none)"}; '
                        f'reason={note or "(no summary)"} ({"OK" if status == "completed" else "FAILED"})')
            # The executor receives role_guidance as a YAML block scalar,
            # including the second line of the structural carrier's brief.
            rendered = '\n'.join('    ' + line for line in expected.splitlines())
            assert prompt.count(rendered) == 1, (key, status, i, prompt.count(rendered))
            assert prompt.index(rendered) > position
            position = prompt.index(rendered)
    print('PRIOR complete', f.mode, len(children), flush=True)


def _terminal_context(f: Any, prompt: str, *, prior: bool = False) -> None:
    _prior_steps(f, prompt)
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        assert not peer.execute("SELECT id FROM tasks WHERE parent_task_id=? AND brief='Must not run'",
                                (f.parent,)).fetchall()
        if f.variant in DIRECT_TERMINALS and not prior:
            assert 'FAN-OUT JOIN CONTEXT' not in prompt and 'Chain aborted at' not in prompt
            if f.variant in DIRECT_STOPS and f.variant.endswith('-later'):
                assert prompt.count(f'Chain: 2 legs ({f.children[0]} → {f.trigger})') == 1
            else:
                assert '[orchestrator] chain summary' not in prompt
            if f.variant in DIRECT_ARCHIVE:
                count, = peer.execute('SELECT count(*) FROM tasks WHERE parent_task_id=?', (f.parent,)).fetchone()
                line = f'**Step {count + 1}** [orchestrator] feedback -- {f.reason} (FAILED)'
                assert prompt.count(line) == 1 and prompt.index(line) > prompt.index(f'delegate [{f.trigger}]')
            return
        if f.scenario == 'recovered-then':
            assert f'Chain aborted at {f.next_leg}: self-blocked' in prompt
            assert 'FAN-OUT JOIN CONTEXT' not in prompt
            return
        raw, = peer.execute("SELECT payload FROM audit_log WHERE task_id=? AND action='fanout_join'",
                            (f.parent,)).fetchone()
        joined = json.loads(raw)
        assert joined['width'] == 2 and joined['children_ids'] == f.members
        header = joined['context_markdown']
        assert f'All 2 fan-out children of {f.parent} are terminal.' in header
        assert "Manager's join directive: Compare both reports" in header
        assert '\n'.join('    ' + line for line in header.splitlines()) in prompt
        last_position = -1
        for i, key in enumerate(f.members, 1):
            agent, status, note, output, verdict, confidence = peer.execute(
                'SELECT t.assigned_agent,t.status,t.note,t.final_output_dir,r.verdict,coalesce(r.confidence_score,80) '
                'FROM tasks t LEFT JOIN task_results r ON r.id=(SELECT max(id) FROM task_results WHERE task_id=t.id) '
                'WHERE t.id=?', (key,)).fetchone()
            failure = key == f.sibling and f.variant in (*BLOCKED_MEMBERS, *MANAGER_FAILURES, *CARRIER_FAILURES,
                                                        'pipeline-failed', 'pipeline-mismatch')
            if f.variant == 'legacy-joint' and key == f.members[0]:
                assert note == f.reason and confidence == 80 and not verdict
                failure = True
            if key == f.sibling and f.variant in MANAGER_FAILURES:
                assert confidence == {'manager-first-rc': 80, 'manager-next-rc': 63, 'manager-escalate': 71,
                                      'manager-supersede': 72, 'legacy-supersede': 72,
                                      'legacy-escalate': 71, 'legacy-explicit': 71, 'legacy-joint': 71}[f.variant] and not verdict
            if f.variant in STOPPED_MEMBERS and key == f.sibling:
                assert status == f.variant and not failure and not verdict
                assert '       Failure: ' not in header
            else:
                assert status == ('failed' if failure else 'completed')
            if key == f.sibling and f.variant in (*PIPELINES, *CARRIER_FAILURES):
                assert not verdict and confidence == 80
            if key == f.sibling and f.variant == 'manager-child':
                assert confidence == 74 and output == 'output/child'
            expected = [f'  [{i}/2] {key} ({agent})', f'       Status: {status}']
            if verdict:
                expected.append(f'       Verdict: {verdict}')
            expected.append(f'       Confidence: {confidence}')
            if note:
                expected.append(f'       Summary: {note[:200]}')
            if output:
                expected.append(f'       Output dir: {output}')
            if status == 'failed':
                if f.variant in BLOCKED_MEMBERS:
                    assert note == 'self-blocked: Private peer blocker'
                expected.append(f'       Failure: {note}')
            block = '\n'.join(expected) + '\n\n'
            assert header.count(block) == 1 and header.index(block) > last_position
            last_position = header.index(block)


def _parked(f: Any) -> None:
    task = f.db.get_task(f.parent)
    assert (task.status.value, task.block_kind.value, task.assigned_agent, task.team,
            task.orchestration_step_count, task.current_session_id) == (
                'in_progress', 'delegated', MANAGER, 'engineering', f.step, f.previous)
    if f.scenario in FAILED_CHILDREN:
        assert f.db.get_task(f.children[-1]).status.value == 'failed'
    else:
        assert f.db.get_task(f.children[0]).status.value == 'completed'
    value = observation(f.db, f.parent)
    assert value['disposition'] == 'pending' and not value['pending'] and not value['has_unfinished']
    assert not value['ordinary_outstanding'] and value['continuation_result_id'] is None
    # The fixture's own control read is not a prepared worker observation.
    if hasattr(f, 'views'):
        with patch.object(f, 'sampling', False):
            assert eligible(f.org.orchestrator, task)
    else:
        assert eligible(f.org.orchestrator, task)
    assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == 1 + f.background


async def _linked(shell: dict, f: Any) -> None:
    from runtime.models import ThreadInvocationPurpose, ThreadRecord
    await _configure(shell, f)
    thread = 'THR-private'
    f.db.insert_thread(ThreadRecord(id=thread, subject='Private linked usage'))
    assert f.db.add_thread_participant(thread, WORKER, added_by='founder')
    reply = f.db.mint_thread_invocation(thread_id=thread, agent_name=WORKER, triggering_seq=0,
                                        purpose=ThreadInvocationPurpose.REPLY)
    response = await f.client.post('/api/v1/orgs/scratch/threads/' + thread + '/dispatch', headers=f.auth,
        json=dict(thread_id=thread, dispatcher=WORKER, invocation_token=reply.invocation_token, brief='Private work'))
    assert response.status_code == 200, response.status_code
    f.parent = response.json()['task_id']
    assert f.db.get_task(f.parent).dispatched_from_thread_id == thread
    assert f.conn.execute("SELECT 1 FROM thread_messages WHERE thread_id=? AND seq=? AND kind='system'",
        (thread, response.json()['system_message_seq'])).fetchone()
    await _advance(f, 'linked')
    assert f.db.get_task(f.parent).status.value == 'completed'
    assert f.conn.execute("SELECT count(*) FROM thread_invocations WHERE thread_id=? AND purpose='task_followup'",
        (thread,)).fetchone()[0] == 1
    shell['check_usage'](f, 'A7 linked')


async def _defer(shell: dict, f: Any, child: str) -> None:
    loop = asyncio.get_running_loop()
    store = f.db._task_pause_store
    writer = store.writer

    async def control(action: str, generation: int) -> None:
        response = await f.client.post(API + '/' + f.parent + '/' + action, headers=f.auth,
                                       json=dict(expected_generation=generation))
        assert response.status_code == 200 and response.json()['changed'], response.status_code

    @contextmanager
    def gate(*args, **kwargs):
        with writer(*args, **kwargs) as pair:
            yield pair
            row = pair[1]
            pause = row and kwargs.get('admission') and any(e['task_id'] == child and
                e['phase'] == 'recovery_deferred' for e in row['journal']['entries'])
        # The journal write has committed and released its locks.
        if pause and not hasattr(f, 'paused'):
            invocation = kwargs['invocation']
            assert invocation.owner == 'recovery' and not f.db._lock._is_owned()
            assert invocation.move_reservation.session_id == invocation.session_id != f.origin
            f.paused = True
            asyncio.run_coroutine_threadsafe(control('pause', row['generation']), loop).result(10)

    with patch.object(store, 'writer', gate):
        f.permits.release()
        assert await asyncio.wait_for(f.retired.get(), 45) == child
    if f.errors:
        raise f.errors[0]
    _idle(f)
    with f.db.coherent_read_view():
        row = store.row_uncommitted(f.parent)
    assert row['held'] and not shell['s6queue'](f)
    entry, = [e for e in row['journal']['entries'] if e['task_id'] == child]
    proof = entry['context']['recovery_return']
    f.reserved = proof['recovery_session_id']
    assert entry['phase'] == 'recovery_deferred' and entry['session_id'] == f.reserved != f.origin
    from runtime.orchestrator.task_pause import fingerprint
    current = f.db.get_task(child)
    assert entry['owner'] == 'recovery' and entry['fingerprint'] == fingerprint(current)
    assert current.current_session_id == f.origin and f.launches == [f.origin]
    assert not f.db.get_latest_task_result(child, WORKER, f.origin)
    assert type(proof['selection_version']) is int
    assert proof == dict(origin_session_id=f.origin, provider_session_id=f.provider_id,
        recovery_session_id=f.reserved, duration_seconds=7, deadline_at=None, selection_version=2,
        origin_executor='codex', requested_model_provider=None if f.scenario == 'preclaim-legacy' else 'qa-private')
    if f.scenario == 'preclaim-legacy':
        # Preserve the original durable five fields. Reload via the actual
        # journal decoder and let Resume adopt this exact preparation.
        with store.writer(child) as (_, durable):
            old, = durable['journal']['entries']
            legacy = old['context']['recovery_return']
            for key in ('selection_version', 'origin_executor', 'requested_model_provider'):
                del legacy[key]
            store.save_journal_uncommitted(durable)
        with f.db.coherent_read_view():
            decoded, = store.row_uncommitted(f.parent)['journal']['entries']
        assert decoded['context']['recovery_return'] == legacy and len(legacy) == 5
    assert not f.conn.execute('SELECT 1 FROM task_completion_recoveries WHERE task_id=?', (child,)).fetchone()
    print('A7 attempts at deferral', f.mode, len(f.attempts), flush=True)
    assert len(f.attempts) == 1
    shell['check_usage'](f, 'A7 deferred ' + f.mode)
    if f.mode == 'landed':
        assert f.db.admit_task_completion_callback(task_id=child, agent=WORKER, session_id=f.origin,
            output_summary='Already landed', confidence_score=80)
        with shell['usage_reader'](f) as reader:
            reader.execute('BEGIN')
            landed, = reader.execute('SELECT id,typeof(id),agent,session_id,status FROM task_results WHERE task_id=?',
                                     (child,))
            f.landed = landed[0]
            assert type(f.landed) is int and landed[1:] == ('integer', WORKER, f.origin, 'completed')
            assert reader.execute('SELECT held,generation FROM task_pause_controls WHERE root_task_id=?',
                                  (f.parent,)).fetchone() == (1, row['generation'])
        f.admitted = _child_snapshot(shell, f, child, 'landed')
        assert not f.admitted[0] and not f.admitted[2]
        # A landed child can also make the parent eligible. Consume it
        # while held, before Resume is allowed to publish the parent.
        owner = entry['owner_identity']
        with patch.object(f.queue, 'enqueue_if_absent', wraps=f.queue.enqueue_if_absent) as discovered:
            await discover_pause_work(f.org, f.queue)
            discovered.assert_any_call('scratch', child, metadata=owner)
        assert shell['s6queue'](f) == [child]
        assert f.queue._queue._queue[0] == ('scratch', child, owner)
        assert f.queue._pending_counts[('scratch', child)] == 1
        await _without_callback(f, child)
        print('A7 held adoption parent puts/pending', f.puts.count(f.parent),
              f.queue._pending_counts[('scratch', f.parent)], flush=True)
        assert f.takes[-1] == child and f.takes.count(child) == 2
        assert shell['s6queue'](f) == [f.parent]
        assert [c.args[1] for c in f.publish.call_args_list] == [f.parent]
        assert f.db.get_task(f.parent).current_session_id == f.previous
        with shell['usage_reader'](f) as reader:
            assert reader.execute('SELECT held,generation FROM task_pause_controls WHERE root_task_id=?',
                                  (f.parent,)).fetchone() == (1, row['generation'])
        assert f.db.get_latest_task_result(child, WORKER, f.origin)['id'] == f.landed
        assert f.db.get_task(child).status.value == 'completed' and f.launches == [f.origin]
    from runtime.orchestrator import authority
    expected = f.parent if f.mode == 'landed' else child
    with patch.object(authority, 'enqueue_task_generation_aware',
                      wraps=authority.enqueue_task_generation_aware) as published:
        prior_puts = len(f.puts)
        await control('resume', row['generation'])
        targets = [call.args[3] for call in published.call_args_list]
        print('A7 resume', f.mode, 'publications', len(targets), 'new puts', len(f.puts) - prior_puts, flush=True)
        if f.mode == 'landed':
            # The child consumer already published this parent. Resume must
            # coalesce it, without entering the generation publisher again.
            assert not targets and len(f.puts) == prior_puts
        else:
            assert targets == [child] and f.puts[prior_puts:] == [child]
            assert published.call_args.kwargs['metadata'] == entry['owner_identity']
    with shell['usage_reader'](f) as reader:
        assert reader.execute('SELECT held,generation FROM task_pause_controls WHERE root_task_id=?',
                              (f.parent,)).fetchone() == (0, row['generation'] + 1)
    assert shell['s6queue'](f) == [expected] and f.puts[-1] == expected
    assert f.queue._pending_counts[('scratch', expected)] == 1


async def _without_callback(f: Any, child: str) -> None:
    before = len(f.entries)
    f.permits.release()
    assert await asyncio.wait_for(f.retired.get(), 45) == child
    if f.errors:
        raise f.errors[0]
    assert len(f.entries) == before
    _idle(f)


def _cancel_join(f: Any) -> None:
    # Independent committed writer, with no wait for the receipt handle.
    assert not f.conn.in_transaction
    with closing(sqlite3.connect(f.db_path, timeout=0)) as peer, peer:
        assert peer.execute('PRAGMA journal_mode').fetchone() == ('wal',)
        now = datetime.now(timezone.utc).isoformat()
        cur = peer.execute("UPDATE tasks SET status='cancelled',cancelled_at=?,updated_at=?,active_chain=NULL,"
                           "block_kind=NULL WHERE id=? AND active_chain IS NOT NULL AND cancelled_at IS NULL",
                           (now, now, f.parent))
        assert cur.rowcount == 1
        f.cancelled = now


def _cancellation_won(f: Any) -> None:
    assert f.puts == f.takes and not f.publish.called and not f.recovery_locks
    assert not f.queue._queue.qsize() and f.actions == ['done']
    assert (f.advance_results, f.clears) == (([None], []) if f.scenario == 'recovered-cas' else ([False], [False]))
    with closing(_reader(f)) as peer:
        assert peer.execute("SELECT status,cancelled_at,current_session_id,orchestration_step_count,active_chain "
                            "FROM tasks WHERE id=?", (f.parent,)).fetchone() == (
                                'cancelled', f.cancelled, f.previous, f.step, None)
        assert not peer.execute("SELECT id FROM audit_log WHERE action='chain_auto_advance'").fetchall()
        assert not peer.execute("SELECT id FROM tasks WHERE parent_task_id=? AND assigned_agent='s3_alt'",
                                (f.parent,)).fetchall()
    _idle(f)
    print('JOIN cancellation wins', f.scenario, f.advance_results, f.clears, flush=True)


async def _first_sibling(f: Any, first: str, last: str, action: str) -> None:
    puts, inputs = len(f.puts), len(f.inputs)
    assert f.members == [first, last]
    if f.variant in (*PIPELINES, *CARRIER_FAILURES):
        assert last == f.sibling and f.db.get_task(last).block_kind == 'delegated'
        last = f.inner
    f.permits.release()
    assert await asyncio.wait_for(f.retired.get(), 45) == first
    if f.errors:
        raise f.errors[0]
    _idle(f)
    assert f.entries[-1][:2] == (action, first)
    assert [item[1] for item in f.queue._queue._queue] == [last] and len(f.puts) == puts
    assert all(row[0] == first for row in f.inputs[inputs:])
    failed = f.variant in BLOCKED_MEMBERS and first == f.sibling
    assert f.db.get_task(first).status == ('failed' if failed else 'completed')
    assert f.db.get_task(last).status == 'pending'
    with closing(_reader(f)) as peer:
        assert not peer.execute('SELECT 1 FROM task_results WHERE task_id=?', (last,)).fetchall()
    _fanout_parked(f)
    print('JOIN first alone, no wake', f.members, action, flush=True)


def _fanout_parked(f: Any) -> None:
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        p, = peer.execute('SELECT active_fanout,block_kind,current_session_id,orchestration_step_count '
                          'FROM tasks WHERE id=?', (f.parent,))
        assert p[1:] == ('delegated', f.previous, f.step) and json.loads(p[0])['children_ids'] == f.members
        assert not peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='fanout_join'",
                                (f.parent,)).fetchall()


async def _stopped_member(f: Any) -> None:
    """A real terminal transition wins over the pending sibling delivery."""
    from runtime.daemon.routes.tasks import _eligible_supersede_block_kind, _close_predecessor_family_and_run_tail
    from runtime.infrastructure.audit_logger import AuditLogger
    from runtime.models import TaskRecord

    async def cancel(key: str) -> None:
        reply = await f.client.post(API + '/' + key + '/cancel', headers=f.auth,
                                    json=dict(rationale='Private terminal case', cascade=False))
        assert reply.status_code == 200, reply.status_code
        row = f.db.get_task(key)
        assert row.status == 'cancelled' and row.cancelled_at == row.completed_at
        assert row.note == 'cancelled by founder: Private terminal case'

    _fanout_parked(f)
    assert list(f.queue._queue._queue) == [('scratch', f.sibling, None)]
    if f.variant == 'cancelled':
        await cancel(f.sibling)
        assert not f.db.get_task(f.sibling).current_session_id
    else:
        assert f.variant == 'superseded'
        # Exercise the shared production writer with a distinct successor
        # root. No thread, thread invocation or live successor is needed.
        async with f.org.db_lock:
            child = f.db.get_task(f.sibling)
            assert _eligible_supersede_block_kind(f.org, child) == 'delegated'
            successor = f.db.insert_revisit_task(lambda: TaskRecord(id=f.db.next_task_id(),
                assigned_agent=MANAGER, team=child.team, brief=child.brief, revisit_of_task_id=child.id))
            assert not _close_predecessor_family_and_run_tail(f.org, AuditLogger(f.db), predecessor=child,
                successor_root=successor.id, pred_block_kind='delegated', actor='founder')
        assert f.db.get_task(child.id).note == 'Resolved: superseded by continuation ' + successor.id
        await cancel(successor.id)
    assert f.db.get_task(f.sibling).status == f.variant
    assert list(f.queue._queue._queue) == [('scratch', key, None) for key in (f.sibling, f.parent)]
    before = _watermark(f), _attempts(f)
    f.permits.release()
    assert await asyncio.wait_for(f.retired.get(), 20) == f.sibling
    if f.errors:
        raise f.errors[0]
    _no_entry(f, *before)
    _idle(f)
    print('ORIGINAL terminal member', f.mode, f.sibling, f.variant, 'stale take inert', flush=True)


def _allocation_rows(f: Any) -> tuple:
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        return tuple(peer.execute(sql).fetchall() for sql in (
            'SELECT id,parent_task_id FROM tasks ORDER BY id',
            'SELECT * FROM workflow_task_ownership ORDER BY task_id',
            'SELECT * FROM task_attribute_admissions ORDER BY task_id',
            'SELECT * FROM task_attribute_value_events ORDER BY rowid',
            'SELECT * FROM task_attachments ORDER BY rowid',
            "SELECT id FROM audit_log WHERE action IN ('chain_auto_advance','task_created',"
            "'task_attribute_set','task_attachment_added') ORDER BY id"))


async def _claim_future(f: Any) -> None:
    from runtime.infrastructure.task_attachment_store import TaskAttachmentStore, validate_task_attachment_refs
    from runtime.models import TaskAttachmentRef, TaskRecord

    orch = f.org.orchestrator
    async with f.org.db_lock:
        material = validate_task_attachment_refs(store=TaskAttachmentStore(orch._paths.task_attachments_dir),
            db=f.db, refs=[TaskAttachmentRef(**f.future)])
        owner = f.db.insert_task_with_attachments(lambda: TaskRecord(id=f.db.next_task_id(), assigned_agent=MANAGER,
            team='engineering', brief='Hold uploaded reference'), run_step._prepare_attachment_params(orch, material),
            MANAGER, attributes={})
    reply = await f.client.post(API + '/' + owner.id + '/cancel', headers=f.auth,
                                json=dict(rationale='Unused root', cascade=False))
    assert reply.status_code == 200 and f.db.get_task(owner.id).status == 'cancelled'
    f.upload_owner = owner.id


def _step_records(peer: sqlite3.Connection, parent: str) -> tuple[list, list]:
    steps = [(i, a, json.loads(p)) for i, a, p in peer.execute(
        "SELECT id,agent,payload FROM audit_log WHERE task_id=? AND action='orchestration_step' ORDER BY id",
        (parent,))]
    reports = peer.execute('SELECT id,agent,session_id,status,confidence_score,output_summary,risks_flagged,'
                           'decision_json FROM task_results WHERE task_id=? ORDER BY id', (parent,)).fetchall()
    return steps, reports


def _feedback_commit(f: Any, parent: str, direct: bool, step: int, prior: tuple[list, list]) -> None:
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        row, = peer.execute('SELECT status,block_kind,active_chain,note,current_session_id FROM tasks WHERE id=?',
                            (parent,))
        sid = f.bound_posts[step - 1]['session_id'] if direct and parent != f.parent else f.previous
        assert row == (('in_progress', 'delegated', None, f.reason, sid) if direct
                       else ('failed', None, None, f.reason, None)), row
        events, results = _step_records(peer, parent)
        # The step counter counts claims. Compare the exact committed history
        # before and after clear, including decisions with a distinct writer.
        assert events[:-1] == prior[0] and (results[:-1] if direct else results) == prior[1]
        trigger, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='completion_report'", (f.trigger,)).fetchone()
        assert events[-1][0] > trigger
        assert len([e for e in events if e[2]['step_number'] == step]) == (2 if direct else 1)
        assert events[-1][1:] == ('orchestrator', dict(step_number=step, decision=dict(action='feedback', reason=f.reason)))
        if direct:
            assert events[-2][2]['decision']['action'] == 'delegate' and events[-2][2]['step_number'] == step
            expected = step + len(f.clear_ids) + 1 if parent != f.parent else step + 1
            assert len(results) == expected and results[-2][2] == sid
            assert results[-1][1:] == (MANAGER, '', 'completed', 0, f.reason, '[]', None)
            assert results[-2][0] < peer.execute('SELECT id FROM task_results WHERE task_id=?',
                                                 (f.trigger,)).fetchone()[0] < results[-1][0]
        else:
            assert len(events) == 1 and not results
            assert not peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='orchestration_step' "
                                    "AND json_extract(payload,'$.decision.action')='feedback'", (f.parent,)).fetchall()
        f.feedback = events[-1][0]
        print('FEEDBACK committed', f.mode, parent, step, f.feedback, f.reason, flush=True)


async def _edit_limit(f: Any, *, restore: bool = False) -> None:
    key = f.definition['definition_id']
    version, limit = (2, 4) if restore else (1, 3)
    response = await f.client.patch(API.removesuffix('/tasks') + '/task-attributes/definitions/' + key,
                                    headers=f.auth, json=dict(expected_version=version, constraints=dict(max_length=limit)))
    assert response.status_code == 200, response.status_code
    with closing(_reader(f)) as peer:
        event, = peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id='config:task_attributes' "
                              "AND action='org_config_write' AND json_extract(payload,'$.definition_id')=? "
                              "AND json_extract(payload,'$.before.version')=?", (key, version))
        payload = json.loads(event[2])
        assert event[1] == payload['actor_kind'] == 'founder' and payload['operation'] == 'update'
        assert payload['before']['version'] == version and payload['after']['version'] == version + 1
        assert payload['after']['constraints'] == {'max_length': limit}
        if restore:
            assert f.edit_id < f.feedback < event[0]
            f.restored_label = f.db.get_task_attribute_definition(key)
            assert f.restored_label['version'] == 3 and f.restored_label['constraints'] == {'max_length': 4}
        else:
            f.edit_id = event[0]


async def _change_proposal(f: Any, prefix: str) -> dict:
    """The original decision validated these future values without using the definitions."""
    label = f.definition['definition_id']
    assert f.db.get_task_attribute_definition(label)['first_used_at'] is None
    errors = {}
    if f.drift not in DRIFT:
        frozen = f.db.archive_task_attribute_definition(label, expected_version=1)
        assert frozen['archived_at'] and frozen['version'] == 2
        return {prefix + f.definition['key']: ['archived_key']}

    if f.drift in ('before-archive', 'restored-first'):
        f.db.update_task_attribute_definition(label, expected_version=1, constraints={'max_length': 3})
        if f.drift == 'restored-first':
            f.db.update_task_attribute_definition(label, expected_version=2, constraints={'max_length': 4})
    if 'retired' in f.proposal:
        key = f.retired_key['definition_id']
        assert f.db.get_task_attribute_definition(key)['first_used_at'] is None
        if f.drift in ('before-archive', 'restored-first'):
            f.db.archive_task_attribute_definition(key, expected_version=1)
        else:
            response = await f.client.post(API.removesuffix('/tasks') + '/task-attributes/definitions/' + key +
                                           '/archive', headers=f.auth, json=dict(expected_version=1))
            assert response.status_code == 200, response.status_code
        errors[prefix + 'retired'] = ['archived_key']

    if f.drift in ('renamed', 'boolean', 'numeric'):
        fields, reasons = {
            'renamed': (dict(key='renamed'), ['unknown_key']),
            'boolean': (dict(type='boolean'), ['expected_boolean']),
            'numeric': (dict(constraints=dict(integer_only=True, min=2)), ['expected_integer', 'below_min']),
        }[f.drift]
        f.db.update_task_attribute_definition(label, expected_version=1, **fields)
        errors[prefix + 'label'] = reasons
    else:
        if f.drift in ('limit', 'mixed', 'restore-before-clear', 'restore-after-clear'):
            await _edit_limit(f)
        if f.drift == 'frozen-use':
            from runtime.infrastructure.db.task_attributes import AttributeStoreError
            f.db.update_task_attribute_definition(label, expected_version=1, constraints={'max_length': 3})
            change = dict(op='set', definition_id=label, value='abc', expected_version=2, expected_revision=0)
            response = await f.client.put(f'{API}/{f.trigger}/attributes', headers=f.auth, json={'changes': [change]})
            assert response.status_code == 200
            assert f.db.get_task_attribute_definition(label)['first_used_at']
            try:
                f.db.update_task_attribute_definition(label, expected_version=2, constraints={'max_length': 4})
            except AttributeStoreError as exc:
                assert 'definition_structure_frozen' in str(exc)
            else:
                raise AssertionError('used definition changed structure')
        if f.drift == 'after-capture':
            await _edit_limit(f)
        if f.drift not in ('after-validation', 'restored-first', 'after-clear', 'before-proposal'):
            errors[prefix + 'label'] = ['above_max_length']
    return errors


def _validation_edit(f: Any, loop: asyncio.AbstractEventLoop, position: str) -> None:
    if f.drift == position:
        # No lock or open transaction can cross the route's own writer.
        assert not f.db._lock._is_owned() and not f.db.in_transaction
        future = asyncio.run_coroutine_threadsafe(
            _edit_limit(f, restore=position in ('restore-after-clear', 'after-capture')), loop)
        future.result(timeout=10)
        print('DEFINITION edited', f.mode, position, f.edit_id, flush=True)


async def _refuse_pending(f: Any, key: str, count: int) -> None:
    """Retire real pre-reservation takes. The parent's later refusal has a different owner."""
    from runtime.infrastructure.task_pause_controls import JournalCapacity
    from runtime.orchestrator import launch_refusals

    pending = f.db.get_task(key)
    assert pending.status == 'pending' and not pending.current_session_id and not pending.orchestration_step_count
    store = f.db._task_pause_store
    moves = f.org.orchestrator._team_moves
    price, submit, execute = store.price_uncommitted, f.queue._submit, f.db.execute
    attempts, works, reads = [], [], []
    baseline = _watermark(f)
    assert not baseline['journal'] and not f.queue._native_work and not f.org._native_task_users

    # The queue starts a real heartbeat concurrently with the take. Bind
    # both full records even when that tick precedes the invocation read.
    write = f.db.update_task_uncommitted
    snapshots = [pending]

    def heartbeat(task_id: str, **fields: Any) -> None:
        write(task_id, **fields)
        if task_id == key and 'last_heartbeat' in fields:
            assert f.db._lock._is_owned() and set(fields) == {'last_heartbeat'}
            current = f.db.get_task(key)
            assert current.last_heartbeat == datetime.fromisoformat(fields['last_heartbeat'])
            if current.status == 'pending':
                assert current == pending.model_copy(update=dict(
                    last_heartbeat=current.last_heartbeat, updated_at=current.updated_at))
                snapshots.append(current)

    def pricing(row: dict, **kwargs: Any) -> Any:
        entries = row['journal']['entries']
        if entries and entries[-1]['task_id'] == key and entries[-1]['phase'] == 'prepared':
            assert f.db.in_transaction and not moves._reservations
            error = JournalCapacity()
            attempts.append((entries[-1]['id'], error))
            raise error
        return price(row, **kwargs)

    def submitted(dispatcher: Any, item: tuple) -> Any:
        work = submit(dispatcher, item)
        assert work.attachment is f.org and work.item == ('scratch', key, None)
        assert work in f.queue._native_work and work in f.org._native_task_users
        works.append(work)
        return work

    def readback(sql: str, parameters: tuple = ()) -> Any:
        if (sql.startswith('SELECT payload FROM audit_log INDEXED BY idx_audit_log_task_id ')
                and parameters == (key, 'task_native_launch_boundary') and sql.endswith('LIMIT 1')):
            assert f.db._lock._is_owned() and not f.db.in_transaction
            with closing(_reader(f)) as peer:
                last, = peer.execute(sql, parameters).fetchone()
            reads.append(json.loads(last))
            if f.loss == 'join-readback':
                def deny(action: int, table: str, column: str, schema: str, cause: str) -> int:
                    if action == sqlite3.SQLITE_READ and table == 'audit_log' and column == 'payload':
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                f.conn.set_authorizer(deny)
                try:
                    return execute(sql, parameters)
                finally:
                    f.conn.set_authorizer(None)
        return execute(sql, parameters)

    fail = run_step._fail
    lost = []

    def pause_before_failure(*args: Any, **kwargs: Any) -> bool:
        assert args[1] == key and len(reads) == 3 and not f.db._lock._is_owned()
        assert store.control(f.parent, held=True, expected_generation=0, actor='founder', sessions=f.org.sessions)
        assert not fail(*args, **kwargs)
        lost.append(key)
        return False

    for n in range(1, count + 1):
        if n > 1:
            await _periodic(f)
        assert list(f.queue._queue._queue) == [('scratch', key, None)]
        before_tick = len(snapshots) - 1
        with (patch.object(f.db, 'update_task_uncommitted', heartbeat),
              patch.object(store, 'price_uncommitted', pricing), patch.object(f.queue, '_submit', submitted),
              patch.object(f.db, 'execute', readback), ExitStack() as faults):
            if f.variant == 'direct-third' and n == 3:
                faults.enter_context(patch.object(run_step, '_fail', pause_before_failure))
            if f.loss == 'join-readback':
                f.permits.release()
                assert await asyncio.wait_for(f.retired.get(), 30) == key
                work, = works
                f.retained_failure = work
                failure, = work.failures
                assert isinstance(failure, sqlite3.DatabaseError) and failure.sqlite_errorcode == sqlite3.SQLITE_AUTH
                assert work in f.queue._native_work and work in f.org._native_task_users and work.invocation is None
                assert work.task.done() and work.run.done() and work.run.exception() is failure and work.tick_returned
                assert not attempts[0][1].retired and not store._live and not store._promises and not moves._reservations
                assert _watermark(f) == baseline and not f.queue._pending_counts
                debit, = reads
                assert debit['count'] == 1 and debit['disposition'] == 'bounded_admission'
                assert debit['invocation_id'] == attempts[0][0] and debit['first_cause'] == debit['refusal']
                with closing(_reader(f)) as peer:
                    event, = peer.execute("SELECT id,payload FROM audit_log WHERE task_id=? "
                                          "AND action='task_native_launch_boundary'", (key,))
                    assert json.loads(event[1]) == debit
                f.child_debits = [event[0]]
                print('PENDING committed debit, readback failed, both registrations retained', key, flush=True)
                return
            await _without_callback(f, key)
        assert len(works) == len(reads) == len(attempts) == n
        work = works[-1]
        identity, error = attempts[-1]
        owner = error.capacity_owner
        assert error.retired and owner.identity == identity and owner.owner == 'ordinary'
        assert owner.task in snapshots[before_tick:] and 'authority_v2_generation' not in owner.metadata
        assert not owner.reserve_entered and not owner.move_reservation and not owner.prepare_complete
        assert not owner.admitted and not owner.commit_entered and not owner.launch_observed
        assert work.invocation is None and work.preparation.result() is work.owner is work.retirement is None
        assert work.tick_returned and not work.failures and work.run.done() and work.run.exception() is None
        assert work.task.done() and work.task.exception() is None
        assert work not in f.org._native_task_users and work not in f.queue._native_work
        assert not store._promises and not store._live and not moves._reservations
        assert not f.queue.untagged_pending('scratch', key)
        if n < 3 or f.variant == 'direct-third':
            assert f.db.get_task(key) == snapshots[-1] and _watermark(f) == baseline
            if n == 3:
                assert lost == [key]
                assert store.control(f.parent, held=False, expected_generation=1, actor='founder', sessions=f.org.sessions)
                assert not f.queue._queue.qsize()
        else:
            failed = f.db.get_task(key)
            assert failed.status == 'failed' and not failed.current_session_id and not failed.orchestration_step_count
            assert failed.note == ('launch_refused: bounded_admission; attempts=3; first_stage=native_admission; '
                                   'inspect task_native_launch_boundary audit and resolve preparation/storage failure '
                                   'before an explicit manager retry')
            assert not _watermark(f)['journal']
            if f.prior in ('failed', 'mixed') and f.step == 3:
                _fanout_parked(f)
                assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
            else:
                assert _queued_return(f).identity[11][0] == key
        with closing(_reader(f)) as peer:
            rows = peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? "
                                "AND action='task_native_launch_boundary' ORDER BY id", (key,)).fetchall()
            assert len(rows) == n and [json.loads(r[2]) for r in rows] == reads
            assert all(r[1] == pending.assigned_agent for r in rows)
            assert not peer.execute('SELECT 1 FROM task_completion_recoveries WHERE task_id=?', (key,)).fetchall()
            assert not peer.execute('SELECT 1 FROM task_results WHERE task_id=?', (key,)).fetchall()
        debit = reads[-1]
        assert type(debit['count']) is int and debit['count'] == n and debit['kind'] == 'refused'
        assert debit['disposition'] == 'bounded_admission'
        assert debit['logical_owner'] == launch_refusals._logical_owner(owner) == reads[0]['logical_owner']
        assert debit['first_cause'] == reads[0]['refusal']
        assert debit['refusal']['stage'] == 'native_admission' and debit['refusal']['exception_class'] == 'JournalCapacity'
        assert (debit['invocation_id'], debit['attempt_id'], debit['session_id']) == (
            identity, owner.refusal_attempt_id, owner.session_id)
        assert len({r[k] for r in reads for k in ('invocation_id', 'attempt_id', 'session_id')}) == 3 * n
        print('PENDING read back and retired', f.mode, key, n, rows[-1][0], flush=True)
    f.child_debits = [r[0] for r in rows]
    f.child_owner = debit['logical_owner']
    f.retired_child = work


async def _cancel_pending(f: Any, key: str, *, queued: bool, remaining: tuple = ()) -> Any:
    reply = await f.client.post(API + '/' + key + '/cancel', headers=f.auth,
                                json=dict(rationale='Private terminal case', cascade=False))
    assert reply.status_code == 200
    leaf = f.db.get_task(key)
    assert leaf.status == 'cancelled' and leaf.completed_at == leaf.cancelled_at and leaf.completed_at
    assert leaf.note == 'cancelled by founder: Private terminal case'
    if f.prior in PRIOR_CANCEL and key == f.sibling:
        assert leaf.current_session_id == f.bound_posts[-1]['session_id'] and leaf.block_kind is None
    else:
        assert not leaf.current_session_id
    items = [key, *remaining] if remaining else [key, f.parent] if queued else [f.parent]
    if f.prior == 'cancel-feedback-first' and key == f.sibling:
        items = [key]
    assert list(f.queue._queue._queue) == [('scratch', task, None) for task in items]
    if queued:
        stale = _watermark(f), _attempts(f)
        await _without_callback(f, key)
        _no_entry(f, *stale)
    return leaf


async def _terminal_chain(f: Any, parent: str, first: str) -> None:
    from runtime.infrastructure import task_attachment_store
    from runtime.task_attributes import AttributeValidationError

    earlier = f.prior in PRIOR_CLEARS and parent == f.sibling
    direct = earlier or parent == f.parent
    stop = not earlier and f.variant in (*DIRECT_STOPS, *CARRIER_STOPS)
    archive = earlier or f.variant in (*DIRECT_ARCHIVE, *CARRIER_ARCHIVE, 'legacy-joint')
    index = int(f.variant.endswith('-later'))
    origin = json.loads(f.db.get_task(parent).active_chain)
    assert origin['step_index'] == 0 and origin['current_child_id'] == first
    assert origin['first_leg_expect_verdict'] == ('' if not earlier and f.variant == 'sole-empty' else 'APPROVE')
    if not earlier and f.variant in SOLE:
        assert direct and not origin['legs'] and f.children == [first]
        source = f.db.get_task(parent)
        assert source.block_kind == 'delegated' and source.note == f'Delegated to {WORKER} (child={first})'
        with closing(_reader(f)) as peer:
            event, = peer.execute("SELECT agent,payload FROM audit_log WHERE id=? AND task_id=? "
                                  "AND action='orchestration_step'", (origin['step_audit_id'], parent))
            step = json.loads(event[1])
            assert event[0] == 'orchestrator' and step['step_number'] == f.step
            assert step['decision']['action'] == 'delegate' and not step['decision'].get('then')
            assert step['decision']['expect_verdict'] == origin['first_leg_expect_verdict']
    if earlier:
        n = len(f.bound_posts)
        manager = f.db.get_task(parent)
        assert manager.current_session_id == f.bound_posts[n - 1]['session_id']
        assert manager.orchestration_step_count == n and manager.revision_count == 0
        assert origin['attributes_actor_id'] == MANAGER and manager.block_kind == 'delegated'
        with closing(_reader(f)) as peer:
            steps, _ = _step_records(peer, parent)
            assert steps[-1][0] == origin['step_audit_id'] and steps[-1][2]['step_number'] == n
            assert steps[-1][2]['decision']['agent'] == f.db.get_task(first).assigned_agent
            assert peer.execute('SELECT actor_id,actor_kind FROM task_attribute_admissions WHERE task_id=?',
                                (first,)).fetchall() == [(MANAGER, 'agent')]
            assert not peer.execute('SELECT 1 FROM task_attribute_initial_values WHERE task_id=?', (first,)).fetchone()
        print('HISTORY trigger pointer', f.mode, n, origin['step_audit_id'], first, flush=True)
    if index:
        await _advance(f, 'child' if direct else 'inner')
        assert f.db.get_task(first).status == 'completed' and not f.queue.untagged_pending('scratch', f.parent)
    snapshot = f.db.get_task(parent).active_chain
    chain = json.loads(snapshot)
    assert chain['step_index'] == index and chain['step_audit_id'] == origin['step_audit_id']
    trigger = f.trigger = chain['current_child_id']
    assert f.db.get_task(trigger).status == 'pending' and f.queue.untagged_pending('scratch', trigger)
    if earlier or f.variant not in SOLE:
        assert chain['legs'][index]['prompt'] == 'Must not run'
    if index:
        if direct:
            f.next_leg = trigger
        else:
            f.last_inner = trigger
    loop = asyncio.get_running_loop()
    if archive:
        assert f.definition['version'] == (2 if f.drift == 'before-proposal' else 1)
        assert list(chain['legs'][index]['attributes'].items()) == list(f.proposal.items())
        f.path = ('' if direct else f'children[{f.members.index(parent)}].') + f'then[{index}].attributes.'
        errors = await _change_proposal(f, f.path)
        f.errors_expected = errors
        f.reason = f'Invalid task attributes: {errors}; no next leg created'
    elif f.variant == 'carrier-validation':
        await _claim_future(f)
    before = _allocation_rows(f)
    clear, advance = f.db.try_clear_chain, f.db.try_advance_chain
    validation = task_attachment_store.validate_task_attachment_refs
    effects = []

    def validate(**kwargs: Any) -> Any:
        try:
            return validation(**kwargs)
        except ValueError as exc:
            detail = json.loads(str(exc))
            assert f.variant == 'carrier-validation' and detail['code'] == 'attachment_already_claimed'
            assert detail['task_id'] == f.upload_owner and detail['storage_key'] == f.future['storage_key']
            effects.append('validation')
            raise

    def attempt(**kwargs: Any) -> bool | None:
        assert kwargs['parent_id'] == parent and kwargs['expected_active_chain_json'] == snapshot
        assert advance(**dict(kwargs, expected_active_chain_json='{}')) is None
        assert f.db.get_task(parent).active_chain == snapshot and _allocation_rows(f) == before
        if archive:
            _validation_edit(f, loop, 'before-validation')
            try:
                advance(**kwargs)
            except AttributeValidationError as exc:
                assert list(exc.errors.items()) == list(errors.items()) and str(exc) == str(errors)
                assert not f.db.in_transaction and _allocation_rows(f) == before
                print('VALIDATION rolled back', f.mode, list(exc.errors.items()), flush=True)
                _validation_edit(f, loop, 'after-validation')
                if f.drift == 'restore-before-clear':
                    archived = f.db.archive_task_attribute_definition(f.neighbour['definition_id'], expected_version=1)
                    assert archived['archived_at'] and archived['version'] == 2
                    f.db.update_task_attribute_definition(f.definition['definition_id'], expected_version=2,
                                                          constraints={'max_length': 4})
                effects.append('archive')
                raise
            raise AssertionError('invalid future proposal advanced')
        assert f.variant == 'carrier-rollback' and kwargs['attachments'][0]['storage_key'] == f.future['storage_key']
        denied = []

        def deny(action: int, table: str, column: str, schema: str, source: str) -> int:
            if action == sqlite3.SQLITE_INSERT and table == 'tasks':
                denied.append(table)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        with f.db._lock:
            f.conn.set_authorizer(deny)
            try:
                result = advance(**kwargs)
            finally:
                f.conn.set_authorizer(None)
        assert denied == ['tasks'] and result is False and not f.db.in_transaction
        assert f.db.get_task(parent).active_chain == snapshot and _allocation_rows(f) == before
        effects.append('rollback')
        return result

    def clearing(key: str, expected: str, **kwargs: Any) -> bool:
        assert (key, expected) == (parent, snapshot) and _allocation_rows(f) == before
        if archive:
            with closing(_reader(f)) as peer:
                peer.execute('BEGIN')
                prior = _step_records(peer, key)
            field = 'expected_owner' if direct else 'expected_outer_owner'
            stale = kwargs[field].model_copy(update={'current_session_id': 'displaced'})
            assert not clear(key, expected, **dict(kwargs, **{field: stale}))
        assert not clear(key, '{}', **kwargs) and f.db.get_task(key).active_chain == snapshot
        assert not f.queue.untagged_pending('scratch', f.parent)
        assert clear(key, expected, **kwargs)
        if archive:
            assert kwargs['attributes_refusal'] == f.reason
            _feedback_commit(f, parent, direct, n if earlier else f.step if direct else 0, prior)
            if earlier:
                f.clear_ids.append(f.feedback)
            _validation_edit(f, loop, 'after-clear')
            # A direct unaudited restoration cannot prove the edit was after clear.
            _validation_edit(f, loop, 'restore-after-clear')
            if hasattr(f, 'edit_id'):
                with closing(_reader(f)) as peer:
                    report, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='completion_report'",
                                           (trigger,)).fetchone()
                if f.drift in ('before-validation', 'after-validation'):
                    assert report < f.edit_id < f.feedback
                elif f.drift == 'after-clear':
                    assert report < f.feedback < f.edit_id
                else:
                    assert f.edit_id < report < f.feedback
                print('VALIDATION persisted order', f.mode, report, f.edit_id, f.feedback, flush=True)
        effects.append('clear')
        assert not clear(key, expected, **kwargs)
        return True

    advance_child = run_step._advance_chain_for_completed_child
    outcomes = []
    verdict = SOLE_RESULTS.get(f.variant, 'APPROVE')

    def observe_outcome(**kwargs: Any) -> str:
        assert kwargs['parent_task_id'] == parent and kwargs['child_task_id'] == trigger
        assert kwargs['expected_active_chain_json'] == snapshot and kwargs['report'].verdict == verdict
        prior = list(effects)
        assert advance_child(**dict(kwargs, expected_active_chain_json='{}')) == 'lost_race'
        assert effects == prior and f.db.get_task(parent).active_chain == snapshot and _allocation_rows(f) == before
        outcome = advance_child(**kwargs)
        outcomes.append(outcome)
        return outcome

    with patch.object(task_attachment_store, 'validate_task_attachment_refs', validate), \
            patch.object(f.db, 'try_advance_chain', attempt), patch.object(f.db, 'try_clear_chain', clearing), \
            patch.object(run_step, '_advance_chain_for_completed_child', observe_outcome):
        if stop:
            if f.variant in RETIRED:
                await _refuse_pending(f, trigger, {'direct-twice': 2, 'direct-third': 3}.get(f.variant, 1))
            if f.gate in ('select', 'recheck'):
                await _register_held(f, 'TASK-999999')
            elif f.gate == 'peer':
                await asyncio.wait_for(_submit_held(f, trigger, slug='peer').wait(), 5)
            elif f.gate == 'live-retry':
                await _periodic(f)
                assert f.db.get_task(trigger).status == 'pending'
                await asyncio.wait_for(_submit_held(f, trigger, pending=True).wait(), 5)
            leaf = await _cancel_pending(f, trigger, queued=f.variant not in RETIRED)
            with closing(_reader(f)) as peer:
                assert not peer.execute('SELECT 1 FROM task_results WHERE task_id=?', (trigger,)).fetchall()
                audit, = peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? AND action='task_cancelled'",
                                      (trigger,)).fetchall()
                last, = peer.execute("SELECT coalesce(max(id),?) FROM audit_log WHERE task_id=? "
                                     "AND action='chain_auto_advance'", (chain['step_audit_id'], parent)).fetchone()
                assert audit[0] > last and audit[1] == 'founder'
                assert json.loads(audit[2]) == dict(rationale='Private terminal case', cascade=False)
                f.stop_id = audit[0]
                if f.variant in RETIRED:
                    if not direct and not index:
                        last, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='fanout_spawned'",
                                             (f.parent,)).fetchone()
                    assert last < f.child_debits[0] <= f.child_debits[-1] < f.stop_id
        else:
            action = ('next-leg' if index else 'child') if direct and not earlier else ('last-inner' if index else 'inner')
            await _advance(f, action)
            assert f.db.get_task(trigger).status == 'completed'
            assert f.db.get_latest_completion_report(trigger).verdict == verdict
    assert effects == (['clear'] if stop or f.variant in SOLE_RESULTS else ['archive', 'clear'] if archive else
                       ['validation', 'validation', 'clear'] if f.variant == 'carrier-validation' else ['rollback', 'clear']), effects
    direct_outcome = 'complete' if f.variant == 'sole-match' else 'wake'
    assert outcomes == ([] if stop else [direct_outcome if direct else 'carrier_refused' if archive else 'admission_failed']), outcomes
    assert _allocation_rows(f) == before
    task = f.db.get_task(parent)
    assert task.active_chain is None
    if not direct:
        assert task.status == 'failed' and not task.current_session_id and parent not in f.takes
        if stop:
            assert task.note == (f'carrier chain leg {trigger} failed; causal_leaf_id={trigger}; causal_status=cancelled; '
                                 'causal_verdict=(none); causal_revisit_of_task_id=(none); causal_reason=' + leaf.note)
        elif not archive:
            assert task.note == f'carrier next-leg admission failed after {trigger}; no next leg created'
            # A late terminal writer loses to the actual failed carrier. It
            # must neither replace its disposition nor run another tail.
            attempts = _attempts(f)
            with patch.object(run_step, '_fail_terminal_tail', wraps=run_step._fail_terminal_tail) as tail:
                assert not run_step._fail(f.org.orchestrator, parent, note='Lost terminal transition')
                tail.assert_not_called()
            assert f.db.get_task(parent) == task and _attempts(f) == attempts
        assert not f.db.get_latest_completion_report(parent)
    print('CHAIN terminal', f.mode, parent, trigger, index, effects, outcomes, 'no successor', flush=True)


async def _manager_before_worker(f: Any, worker: str) -> None:
    # Take the real peer, but delay dispatch until the manager has closed.
    assert f.members == [f.sibling, worker]
    f.held_peer, f.peer_taken = asyncio.Event(), asyncio.Event()
    try:
        f.permits.release()
        assert await asyncio.wait_for(f.retired.get(), 30) == f.sibling
        if f.errors:
            raise f.errors[0]
        f.permits.release()
        await asyncio.wait_for(f.peer_taken.wait(), 10)
        assert f.db.get_task(worker).status == 'pending'
        await _manager_failure(f, first_done=True)
        assert not f.queue.untagged_pending('scratch', f.parent)
    finally:
        f.held_peer.set()
    assert await asyncio.wait_for(f.retired.get(), 35) == worker
    if f.errors:
        raise f.errors[0]
    assert f.db.get_task(worker).status == 'completed' and f.takes.count(worker) == 1
    _idle(f)


async def _manager_failure(f: Any, *, first_done: bool = False, shell: dict | None = None) -> None:
    key = f.sibling
    first_rc = f.variant == 'manager-first-rc' or f.prior == 'absent'
    if f.prior in PRIOR_FEEDBACK:
        await _feedback_terminal(f, first_done, shell)
        return
    if not first_rc:
        if not first_done:
            await _advance(f, 'inner-delegate')
        assert f.entries[-1][:2] == ('inner-delegate', key)
        assert f.db.get_task(key).block_kind == 'delegated' and not f.queue.untagged_pending('scratch', f.parent)
        _fanout_parked(f)
        await _advance(f, 'inner')
        assert f.db.get_task(f.inner).status == 'completed' and f.queue.untagged_pending('scratch', key)
        assert not f.queue.untagged_pending('scratch', f.parent)
        _fanout_parked(f)
    if f.variant in NO_POST or f.prior in PRIOR_DISPLAY:
        if f.prior in ('subscribe-first', 'release-first'):
            assert shell is not None
            await _closing_join(shell, f, key)
        elif not first_done or not first_rc:
            await _without_callback(f, key)
        expected = 'agent session failed (rc=7)'
    else:
        denial = f.db.try_fail_nonroot_manager_supersede
        denied = []

        def observed(*args: Any, **kwargs: Any) -> bool:
            assert not denial(*args, **dict(kwargs, actor_session_id='stale'))
            assert f.db.get_task(key).status == 'in_progress' and not f.queue.untagged_pending('scratch', f.parent)
            won = denial(*args, **kwargs)
            denied.append((args[0], kwargs['actor_session_id'], won))
            return won

        with patch.object(f.db, 'try_fail_nonroot_manager_supersede', observed):
            await _advance(f, 'inner-done')
        if f.variant in ('manager-supersede', 'legacy-supersede'):
            assert denied == [(key, f.entries[-1][2], True)]
            expected = 'manager supersede refused: non-root task ' + key
        else:
            assert not denied
            reason = f.legacy['reason'] if f.variant in LEGACY_FAILURES else QUESTION
            expected = f'non-root escalation requested ({reason}); routed to parent'
    child = f.db.get_task(key)
    sid = child.current_session_id
    step = 1 if first_rc else 2
    assert child.status == 'failed' and child.completed_at and child.note == expected, child.note
    assert child.orchestration_step_count == f.takes.count(key) == step
    assert f.inputs.count((key, MANAGER, sid)) == 1 and child.block_kind is None
    _settled(f, sid)
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        assert not peer.execute('SELECT 1 FROM manager_supersessions').fetchone()
        assert not peer.execute('SELECT 1 FROM task_completion_recoveries WHERE task_id=?', (key,)).fetchone()
        assert not peer.execute('SELECT 1 FROM tasks WHERE revisit_of_task_id=?', (key,)).fetchone()
        rows = peer.execute('SELECT id,session_id,status,confidence_score,decision_json FROM task_results '
                            'WHERE task_id=? AND agent=? ORDER BY id', (key, MANAGER)).fetchall()
        events = [(i, a, k, json.loads(p)) for i, a, k, p in peer.execute(
            "SELECT id,agent,action,payload FROM audit_log WHERE task_id=? ORDER BY id", (key,))]
        start, = [i for i, a, k, p in events if k == 'session_start' and a == MANAGER
                  and p['session_id'] == sid and p['invocation_purpose'] == 'manager_decision']
        later = [e for e in events if e[0] > start]
        end, = [e for e in later if e[2] == 'session_end']
        assert end[1] == MANAGER and 'session_id' not in end[3] and not any(e[2] == 'session_start' for e in later)
        assert peer.execute('SELECT count(*) FROM authority_policy_v2_session_bindings '
            'WHERE root_task_id=? AND manager_agent=? AND manager_session_id=?',
            (key, MANAGER, sid)).fetchone() == (int(f.variant not in LEGACY_FAILURES),)
        if step == 2:
            prior = rows.pop(0)
            assert prior[1] != sid and prior[2:4] == ('completed', 63) and json.loads(prior[4])['action'] == 'delegate'
        reports = [e for e in later if e[2] == 'completion_report']
        steps = [e for e in later if e[2] == 'orchestration_step']
        if f.variant in NO_POST or f.prior in PRIOR_DISPLAY:
            assert not rows and not reports and not steps
            if f.prior in PRIOR_DISPLAY:
                f.failure_end = end[0]
                if step == 2:
                    applied, = [e for e in events if e[2] == 'orchestration_step']
                    assert applied[0] < start and applied[3]['step_number'] == 1
                    assert applied[3]['decision']['action'] == 'delegate'
                    assert f.db.get_task(f.inner).status == 'completed'
        else:
            report, = reports
            decision, = steps
            row, = rows
            action = f.legacy['action'] if f.variant in LEGACY_FAILURES else f.variant.removeprefix('manager-')
            assert row[:4] == (f.entries[-1][3], sid, 'completed', 71 if action == 'escalate' else 72)
            assert report[1] == MANAGER and end[0] < report[0] < decision[0]
            assert decision[1] == 'orchestrator' and decision[3]['step_number'] == step
            if f.variant in LEGACY_FAILURES:
                from runtime.models import NextStep
                bindings = [p for _, a, k, p in events if k == 'authority_policy_session_binding'
                            and a == MANAGER and p['session_id'] == sid]
                assert bindings == [dict(mode='legacy_static', session_id=sid)]
                raw = json.dumps(f.legacy)
                assert row[4] is None and report[3]['decision'] is None
                assert not {'_result_row_id', '_result_session_id'}.intersection(report[3])
                assert report[3]['output_summary'] == raw
                assert peer.execute('SELECT output_summary FROM task_results WHERE id=?', (row[0],)).fetchone() == (raw,)
                assert decision[3]['decision'] == NextStep(**f.legacy).model_dump(exclude_none=True)
                from runtime.orchestrator.orchestrator import completion_report_from_result_row
                with closing(peer.execute('SELECT * FROM task_results WHERE id=?', (row[0],))) as current:
                    record = dict(zip((c[0] for c in current.description), current.fetchone(), strict=True))
                parse = f.org.orchestrator._parse_next_step
                assert parse(completion_report_from_result_row(key, record)).action == action
                fallbacks = ['I need help', '[]', '{"action":"supersede","attestation":{}}']
                f.fallbacks = []
                for text in fallbacks:
                    fallback = parse(completion_report_from_result_row(key, dict(record, output_summary=text)))
                    assert fallback.action == 'escalate' and fallback.reason
                    f.fallbacks.append((text, fallback.model_dump(exclude_none=True)))
                if f.variant == 'legacy-explicit':
                    assert f.fallbacks[1][1] == decision[3]['decision']
                assert parse(completion_report_from_result_row(key, dict(record, decision_json=raw,
                    output_summary='{"action":"done","summary":"wrong"}'))).action == action
            else:
                assert report[3]['_result_row_id'] == row[0] and report[3]['_result_session_id'] == sid
                assert decision[3]['decision']['action'] == json.loads(row[4])['action'] == action
            if action == 'escalate' and f.variant not in LEGACY_FAILURES:
                assert decision[3]['decision']['reason'] == QUESTION
                assert json.loads(row[4])['escalation'] == ESCALATION
                assert report[3]['output_summary'] == ANSWER
        print('MANAGER terminal', f.mode, key, sid, start, end[0], 'result IDs', [r[0] for r in rows], flush=True)


def _original_ready(f: Any) -> None:
    if f.gate in ('select', 'recheck', 'live-retry'):
        assert f.queue._native_work == f.org._native_task_users == {f.held_work}
        assert not f.org.sessions.iter_active() and not f.db._task_pause_store._live
    elif f.gate == 'peer':
        assert f.queue._native_work == f.state.orgs['peer']._native_task_users == {f.held_work}
        assert not f.org._native_task_users and not f.org.sessions.iter_active() and not f.db._task_pause_store._live
    else:
        _idle(f)
    assert f.step == (5 if f.prior in PRIOR_REPEAT else 4 if f.prior or f.variant in HISTORY else 3)
    if f.variant in (*DIRECT_TERMINALS, 'legacy-joint'):
        expected = {'direct-twice': 2, 'direct-third': 3}.get(f.variant, 1)
        assert f.takes.count(f.trigger) == expected + int(f.gate in ('live-retry', 'peer'))
        assert not f.consumptions and not f.launches
    else:
        assert len(f.consumptions) == 1 and len(f.launches) == 2
        assert all(proc.poll() is not None for proc in f.processes)
    assert f.takes.count(f.parent) == f.step and f.puts.count(f.parent) == f.step + 1
    f.original = (tuple(f.takes), tuple(f.inputs), tuple(f.puts))
    f.before_original = _watermark(f), _attempts(f)
    assert len(f.deliveries) == int(f.variant in ('prior-retry', 'retry-stop') or f.prior in PRIOR_REPEAT and f.step == 5)
    assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
    assert f.queue.untagged_pending('scratch', f.parent) and f.actions == ['done']
    for _, _, sid, _ in f.entries:
        if f.phase == 'resume-b' and sid in f.closed_sessions:
            # The previous interpreter checked its own native close and move.
            assert sid not in f.handles
            continue
        _settled(f, sid)
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        assert peer.execute('SELECT status,block_kind,current_session_id,orchestration_step_count,active_chain '
            'FROM tasks WHERE id=?', (f.parent,)).fetchone() == ('in_progress', 'delegated', f.previous, f.step, None)
        assert peer.execute('SELECT state FROM workflow_seq_runs').fetchall() == [('finished',)]
        assert peer.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone() == (1,)
        assert not _unread(f)
        if f.prior == 'middle-wait':
            assert peer.execute('SELECT id,task_id,agent_name,status,exit_code FROM jobs').fetchall() == [
                ('JOB-999', f.middle, WORKER, 'completed', 0)]
        elif f.prior in PRIOR_WAITS:
            expected = [('JOB-901', f.parent, MANAGER, 'completed')]
            if f.prior == 'wait-delayed':
                expected.append(('JOB-903', f.sibling, MANAGER, 'completed'))
            for step in range(1, PRIOR_WAITS[f.prior] + 1):
                expected.extend((job, f.sibling, MANAGER, outcome)
                                for job, outcome in _resume_payload(f, step)['job_outcomes'].items())
            assert peer.execute('SELECT id,task_id,agent_name,status FROM jobs ORDER BY id').fetchall() == sorted(expected)
        else:
            assert not peer.execute('SELECT 1 FROM jobs').fetchone()
        assert not peer.execute("SELECT id FROM tasks WHERE brief LIKE 'Must not run%'").fetchall()
        assert not peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='task_native_launch_boundary' "
                                "AND json_extract(payload,'$.kind')='refused'", (f.parent,)).fetchall()
    print('ORIGINAL ready', f.mode, f.parent, f.step, f.previous, 'untagged', flush=True)


async def _inner_member(shell: dict, f: Any) -> None:
    if f.variant in MANAGER_FAILURES:
        await _manager_failure(f)
        return
    if f.variant in CARRIER_FAILURES:
        await _terminal_chain(f, f.sibling, f.inner)
        return
    if f.variant in ('manager-child', 'superseded'):
        await _advance(f, 'inner-delegate')
        assert f.db.get_task(f.sibling).block_kind == 'delegated'
        assert f.queue.untagged_pending('scratch', f.inner)
        _fanout_parked(f)
        await _advance(f, 'inner')
        assert f.db.get_task(f.inner).status == 'completed'
        assert f.queue.untagged_pending('scratch', f.sibling)
        _fanout_parked(f)
        if f.variant == 'superseded':
            await _stopped_member(f)
            return
        await _advance(f, 'inner-done')
        assert f.db.get_task(f.sibling).status == 'completed'
        assert f.takes.count(f.sibling) == 2
    else:
        assert f.variant in PIPELINES
        carrier = f.db.get_task(f.sibling)
        assert carrier.task_type == 'subtask' and carrier.current_session_id is None
        assert carrier.reasoning_effort_override == f.db.get_task(f.inner).reasoning_effort_override == 'medium'
        with closing(_reader(f)) as peer:
            assert peer.execute('SELECT task_id,storage_key FROM task_attachments ORDER BY ordinal').fetchall() == [
                (f.sibling, r['storage_key']) for r in f.refs]
        if f.variant in CARRIER_RANGES:
            _carrier_noise(f)
        await _advance(f, 'inner')
        if f.variant != 'expect-only':
            chain = json.loads(f.db.get_task(f.sibling).active_chain)
            f.last_inner = chain['current_child_id']
            assert chain['step_index'] == 1 and f.db.get_task(f.last_inner).reasoning_effort_override == 'low'
            assert f.queue.untagged_pending('scratch', f.last_inner)
            _fanout_parked(f)
            if f.variant == 'pipeline-close':
                await _closing_join(shell, f, f.last_inner)
            else:
                if f.variant == 'pipeline-sparse':
                    _carrier_noise(f)
                await _advance(f, 'last-inner')
                if f.variant == 'pipeline-sparse':
                    chain = json.loads(f.db.get_task(f.sibling).active_chain)
                    f.tail_inner = chain['current_child_id']
                    assert chain['step_index'] == 2 and f.queue.untagged_pending('scratch', f.tail_inner)
                    _fanout_parked(f)
                    await _advance(f, 'tail-inner')
        carrier = f.db.get_task(f.sibling)
        assert not carrier.active_chain and not carrier.current_session_id
        assert f.sibling not in f.takes
        with closing(_reader(f)) as peer:
            assert not peer.execute('SELECT 1 FROM task_results WHERE task_id=?', (f.sibling,)).fetchall()
        if f.variant == 'pipeline-failed':
            assert f'causal_leaf_id={f.last_inner}' in carrier.note and 'Private inner blocker' in carrier.note
        elif f.variant == 'pipeline-mismatch':
            assert carrier.note == "carrier verdict mismatch: expected 'APPROVE', got 'REQUEST_CHANGES'"
        else:
            assert carrier.note == 'carrier chain complete'
    print('INNER terminal', f.mode, f.sibling, f.inner, f.db.get_task(f.sibling).status, flush=True)


def _joined_siblings(f: Any) -> None:
    _fanout_parked(f)
    for key in f.members:
        failed = f.variant in (*BLOCKED_MEMBERS, *MANAGER_FAILURES, *CARRIER_FAILURES, 'pipeline-mismatch', 'pipeline-failed') and key == f.sibling
        if f.variant in STOPPED_MEMBERS and key == f.sibling:
            assert f.db.get_task(key).status == f.variant
        else:
            assert f.db.get_task(key).status == ('failed' if failed else 'completed')
    assert f.queue.untagged_pending('scratch', f.parent)
    assert f.queue._queue.qsize() == 1 and f.puts.count(f.parent) == f.takes.count(f.parent) + 1
    assert f.recovery_locks == ([] if f.scenario == 'recovered-first' else ['select', 'put'])
    assert f.join_effects == ([] if f.scenario == 'recovered-first' else [f.parent])
    print('JOIN last wakes once', f.scenario, f.members, flush=True)


async def _recovered_then(shell: dict, f: Any, child: str) -> None:
    with closing(_reader(f)) as c:
        c.execute('BEGIN')
        parked, = c.execute('SELECT status,block_kind,orchestration_step_count,current_session_id,active_chain '
                            'FROM tasks WHERE id=?', (f.parent,))
        assert parked[:4] == ('in_progress', 'delegated', f.step, f.previous)
        advances = [json.loads(raw) for raw, in c.execute("SELECT payload FROM audit_log WHERE task_id=? "
                    "AND action='chain_auto_advance'", (f.parent,))]
        if f.scenario == 'recovered-final':
            advance, = advances
            assert advance['spawned_child_id'] == child and advance['leg_index'] == 1
            assert f.db.get_task(advance['triggering_child_id']).assigned_agent == 's3_alt'
            assert not f.advance_results and f.clears == [True] and parked[4] is None
            assert f.recovery_locks == ['select', 'put'] and f.join_effects == [f.parent]
            assert shell['s6queue'](f) == [f.parent] and f.queue.untagged_pending('scratch', f.parent)
            print('JOIN recovered final leg, matched clear', child, f.mode, flush=True)
            return
        if f.scenario != 'recovered-then':
            assert f.clears == [True] and f.recovery_locks == ['select', 'put']
            assert f.join_effects == [f.parent]
            assert not advances and parked[4] is None
            assert f.advance_results == ([False] if f.scenario == 'recovered-rollback' else [])
            assert not c.execute("SELECT id FROM tasks WHERE parent_task_id=? AND assigned_agent='s3_alt'",
                                 (f.parent,)).fetchall()
            assert shell['s6queue'](f) == [f.parent] and f.queue.untagged_pending('scratch', f.parent)
            print('JOIN matched clear', f.scenario, child, f.advance_results, flush=True)
            return
        chain = json.loads(parked[4])
        assert f.advance_results == [True] and not f.clears
        print('RECOVERED then', child, chain['step_index'], chain['current_child_id'], advances, shell['s6queue'](f),
              flush=True)
        assert len(advances) == 1, ('consumed recovery did not advance', child)
        f.next_leg = advances[0]['spawned_child_id']
        assert advances[0]['triggering_child_id'] == child and advances[0]['leg_index'] == 1
        assert chain['step_index'] == 1 and chain['current_child_id'] == f.next_leg != child
        leg, = c.execute("SELECT id,status,brief FROM tasks WHERE parent_task_id=? AND assigned_agent=? AND id<>?",
                         (f.parent, WORKER if f.variant == 'retry-blocked' else 's3_alt', child))
        assert leg[:2] == (f.next_leg, 'pending')
        assert leg[2].startswith('Continue the recovered work') and child in leg[2] and 'Private return' in leg[2]
    assert shell['s6queue'](f) == [f.next_leg] and f.puts.count(f.next_leg) == 1
    assert f.join_effects == [f.next_leg]
    await _advance(f, 'next-leg')
    assert f.db.get_task(f.next_leg).status == ('failed' if f.variant in BLOCKED_MEMBERS else 'completed')
    assert f.clears == [True]
    assert f.db.get_task(f.parent).active_chain is None
    if f.loss.startswith(('last-', 'join-')) or f.loss == 'unpaid':
        expected = 'REQUEST_CHANGES' if f.loss == 'last-mismatch' else 'APPROVE'
        assert chain['legs'][0]['expect_verdict'] == 'APPROVE'
        with closing(_reader(f)) as peer:
            assert peer.execute('SELECT r.verdict FROM task_results r JOIN tasks t ON t.id=r.task_id '
                                'AND t.current_session_id=r.session_id AND t.assigned_agent=r.agent '
                                'WHERE t.id=?', (f.next_leg,)).fetchall() == [(expected,)]
        print('JOIN terminal leg expected APPROVE, landed', expected, flush=True)
    assert shell['s6queue'](f) == [f.parent] and f.queue.untagged_pending('scratch', f.parent)


async def _preclaim_failure(shell: dict, f: Any, child: str) -> None:
    from runtime.orchestrator import task_pause
    from runtime.orchestrator.canonical_roster import canonical_roster
    from runtime.orchestrator.prompt_loader import load_agent_with_revision

    original = task_pause.check_recovery_selection
    worker = f.root / 'org/agents' / (WORKER + '.md')
    saved = worker.read_bytes()
    from runtime.orchestrator import task_selection
    legacy = f.scenario == 'preclaim-legacy'
    busy = f.scenario in ('preclaim-busy', 'preclaim-held')
    invalid = f.scenario == 'preclaim-selection'
    unknown = f.scenario == 'preclaim-unknown'
    callback = f.scenario == 'preclaim-callback'
    reason = ('agent selection unavailable' if busy else 'invalid effective model or reasoning effort' if invalid
              else 'original selection unverifiable' if legacy else 'executor or provider changed')
    release = threading.Event()
    holders = []
    moves, store = f.org.orchestrator._team_moves, f.db._task_pause_store
    recover, close = task_pause.TaskInvocation.recover_return, task_pause.TaskInvocation.close
    arbitrate = run_step._refuse_recovery
    gates = []

    def convert(owner, result):
        if not legacy:
            assert owner.session_id == f.origin and owner.task.id == child
            assert owner.move_reservation.quiescent and not owner.unsettled
            assert (owner.identity, f.origin) in store._promises
            if unknown:
                # Exercise the real split. Never manufacture a second journal row.
                owner.unsettled = True
        return recover(owner, result)

    def refuse(orch, task, agent, result, invocation, claimed_sid, error):
        assert not f.db._lock._is_owned() and error == reason and claimed_sid is None
        assert denied == [(invocation.identity, invocation.session_id)]
        if callback:
            assert f.db.admit_task_completion_callback(task_id=child, agent=WORKER, session_id=f.origin,
                output_summary='Already landed', confidence_score=80)
            with closing(_reader(f)) as peer:
                f.landed, = peer.execute('SELECT id FROM task_results WHERE task_id=? AND session_id=?',
                                         (child, f.origin)).fetchone()
            assert type(f.landed) is int
        outcome = arbitrate(orch, task, agent, result, invocation, claimed_sid, error)
        if callback:
            row, recovery = outcome
            assert row['id'] == f.landed and not recovery
        else:
            assert outcome is None and f.db.get_task(child).status == 'failed'
        gates.append('arbitrated')
        return outcome

    def retirement(owner, **kwargs):
        key, sid = denied[0]
        assert owner.identity == key and owner.session_id == sid and key not in store._live
        assert moves._reservations[key] is owner.move_reservation and not f.queue._queue.qsize()
        assert not f.db._lock._is_owned()
        assert not f.org.sessions.get_active(child, WORKER)
        assert any(e['id'] == key and e['session_id'] == sid for e in _watermark(f)['journal'])
        if not busy:
            run_step._enqueue_parent_if_waiting(owner.orch, child)
            assert not f.queue._queue.qsize()
        gates.append('before-close')
        result = close(owner, **kwargs)
        assert result['removed'] and all(e['id'] != key for e in _watermark(f)['journal'])
        if not busy:
            run_step._enqueue_parent_if_waiting(owner.orch, child)
        assert key in moves._reservations and not f.queue._queue.qsize()
        gates.append('after-close')
        return result
    denied = []

    def select(orch, task, agent, result):
        assert (task.id, agent, result.session_id) == (child, WORKER, f.origin)
        assert result.agent_session_id == f.provider_id
        if legacy:
            assert result._codex_origin is None and result is not f.returns[0]
        else:
            assert result.returncode == 0 and result.provider_launched
        assert not f.db._lock._is_owned()
        entry, = [e for e in _watermark(f)['journal'] if e['owner'] == 'recovery']
        proof = entry['context']['recovery_return']
        assert entry['owner'] == 'recovery' and entry['phase'] == 'recovery_deferred'
        assert entry['session_id'] == proof['recovery_session_id'] != f.origin
        assert proof['origin_session_id'] == f.origin and proof['provider_session_id'] == f.provider_id
        assert proof['deadline_at'] is None and (entry['id'], f.origin) not in store._promises
        assert moves._reservations[entry['id']].session_id == entry['session_id']
        assert not f.db.get_claimed_task_completion_recovery(task_id=child, agent=agent)
        if legacy:
            assert len(proof) == 5 and 'selection_version' not in proof
        else:
            assert proof['selection_version'] == 2
        assert task.current_session_id == f.origin and f.handles[f.origin].poll() is not None
        assert not f.db.get_latest_task_result(child, WORKER, f.origin)
        held = threading.Event()

        def occupy():
            with canonical_roster(f.root):
                held.set()
                assert release.wait(12)

        peer = threading.Thread(target=occupy)
        try:
            if busy:
                peer.start()
                holders.append(peer)
                assert held.wait(4)
            elif invalid:
                resolver = task_selection.resolve_task_selection

                def effective(selected, model, effort):
                    assert selected.executor == 'codex' and selected.model_provider is None
                    assert (model, effort) == (task.model_override, task.reasoning_effort_override)
                    # Invalid overrides are rejected before ordinary admission.
                    # Vary only this resolver input after the original execution.
                    return resolver(selected, model, 'invalid-effort')

                with patch.object(task_selection, 'resolve_task_selection', effective):
                    original(orch, task, agent, result)
                raise AssertionError('invalid effective effort selected')
            elif not legacy:
                with canonical_roster(f.root):
                    selected, _ = load_agent_with_revision(orch._paths, agent)
                    assert selected.model_provider is None and selected.executor == 'codex'
                    from dataclasses import replace
                    changed = replace(selected, model_provider='qa-private')
                    worker.write_text(shell['render_agent_text'](changed))
                    assert load_agent_with_revision(orch._paths, agent)[0].model_provider == 'qa-private'
            original(orch, task, agent, result)
        except task_pause.RecoveryRefused as exc:
            assert str(exc) == reason
            if invalid:
                assert isinstance(exc.__cause__, task_selection.TaskSelectionError)
            denied.append((entry['id'], entry['session_id']))
            raise
        finally:
            if f.scenario == 'preclaim-busy':
                release.set()
                peer.join(4)
                assert not peer.is_alive()
            elif not (busy or invalid or legacy):
                with canonical_roster(f.root):
                    worker.write_bytes(saved)
        raise AssertionError('recovery unexpectedly selected')

    def observe(*args):
        try:
            return select(*args)
        except task_pause.RecoveryRefused:
            raise
        except BaseException as exc:
            f.errors.append(exc)
            raise

    try:
        with patch.object(task_pause, 'check_recovery_selection', observe), \
                patch.object(task_pause.TaskInvocation, 'recover_return', convert), \
                patch.object(run_step, '_refuse_recovery', refuse), \
                patch.object(task_pause.TaskInvocation, 'close', retirement):
            await _without_callback(f, child)
    finally:
        release.set()
        for peer in holders:
            await asyncio.to_thread(peer.join, 4)
            assert not peer.is_alive()
    print('PRECLAIM observed', f.scenario, gates, f.db.get_task(child).status,
          [e['phase'] for e in _watermark(f)['journal']], shell['s6queue'](f), flush=True)
    assert gates == ['arbitrated', 'before-close', 'after-close']
    assert worker.read_bytes() == saved
    (owner, reserved), = denied
    assert f.launches == [f.origin] and f.returns[0]._codex_origin.session_id == f.origin
    assert f.returns[0].provider_launched and f.returns[0].returncode == 0
    tail, = [tail for item, tail in f.tails if item.task.id == child and tail['close_disposition']]
    assert tail['close_disposition']['removed'] and tail['release_disposition']['removed']
    assert tail['release_disposition']['session_id'] == reserved
    assert owner not in moves._reservations and owner not in store._live
    assert not any(sid in (reserved, f.origin) for _, sid in store._promises)
    print('PRECLAIM conversion, arbitration and exact retirements', gates, f.origin, reserved, flush=True)
    if callback:
        assert not f.consumptions and not _watermark(f)['journal']
        assert f.db.get_task(child).status == 'completed'
        assert f.db.get_task(child).current_session_id == f.origin
        assert [call.kwargs.get('result_row_id') for call in f.consume.call_args_list
                if call.args[1] == child] == [f.landed]
        print('PRECLAIM late callback consumed once', f.landed, shell['s6queue'](f), flush=True)
        assert shell['s6queue'](f) == [f.parent], 'missing callback winner handoff'
        assert not _queued_return(f).repair
        return
    with closing(_reader(f)) as peer:
        assert peer.execute('SELECT 1 FROM task_completion_recoveries WHERE task_id=?', (child,)).fetchall() == []
        assert peer.execute('SELECT 1 FROM task_results WHERE task_id=?', (child,)).fetchall() == []
        assert peer.execute('SELECT current_session_id,status,note,orchestration_step_count FROM tasks WHERE id=?',
                            (child,)).fetchone() == (f.origin, 'failed', 'Completion recovery refused: ' + reason, 1)
        events = peer.execute("SELECT agent,action,payload FROM audit_log WHERE task_id=? AND action IN "
            "('session_start','task_native_launch_boundary','session_end','completion_report') ORDER BY id",
            (child,)).fetchall()
        assert [e[0] for e in events] == [WORKER] * 3
        interval = [(e[1], json.loads(e[2]).get('session_id')) for e in events]
        assert interval == [('session_start', f.origin), ('task_native_launch_boundary', f.origin), ('session_end', None)]
        boundary = json.loads(events[1][2])
        assert boundary['kind'] == 'started' and boundary['count'] == 0
        assert peer.execute("SELECT agent,session_id,executor,invocation_purpose FROM session_token_usage "
                            "WHERE task_id=?", (child,)).fetchall() == [(WORKER, f.origin, 'codex', None)]
        print('PRECLAIM interval', interval, flush=True)
    if unknown:
        original_entry, = _watermark(f)['journal']
        assert original_entry['phase'] == 'unknown' and original_entry['session_id'] == f.origin
        assert original_entry['context']['producer_settled'] and original_entry['context']['execution_unknown']
        assert moves._reservations[original_entry['id']].session_id == f.origin
    else:
        assert not _watermark(f)['journal']
    print('PRECLAIM failed', child, f.origin, reserved, reason, flush=True)


async def _active_producer(f: Any, key: str, sid: str, phase: str) -> None:
    current = f.db.get_task(key)
    assert current.status == 'in_progress' and current.current_session_id == sid
    # A successful completion route clears the tracker while the provider
    # is still live. This is not proof that its outer custody has settled.
    tracked = f.org.sessions.get_by_session(sid)
    assert tracked == ((key, current.assigned_agent) if phase == 'input' else None)
    assert f.handles[sid].poll() is None
    with closing(_reader(f)) as reader:
        n, = reader.execute('SELECT count(*) FROM task_results WHERE task_id=? AND session_id=?',
                            (key, sid)).fetchone()
        assert n == int(phase == 'reported')
    state = _watermark(f)
    attempts = _attempts(f)
    await _periodic(f)
    _no_entry(f, state, attempts, takes=0)
    print('PRODUCER live', key, phase, 'tracked', tracked is not None, 'results', n, flush=True)


async def _closing_pair(f: Any) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation

    loop, queue = asyncio.get_running_loop(), f.queue
    source = f.variant.startswith('ordinary-source-')
    keys = [f.parent] if source else f.members
    assert len(queue._worker_tasks) >= 3 and [item[1] for item in queue._queue._queue] == keys
    gate = {key: (asyncio.Event(), threading.Event()) for key in keys}
    close, prepare, wait = TaskInvocation.close, TaskInvocation.prepare, queue._join_native
    entered = asyncio.Event()
    picked, staged = [], []
    before = f.takes.count(f.parent)

    def closing_member(owner, **kwargs):
        key = owner.task.id
        if key in gate and not picked:
            assert not f.db._lock._is_owned() and not owner.orch._team_moves.gate._is_owned()
            assert owner.move_reservation.quiescent and owner.move_reservation.owner_live
            loop.call_soon_threadsafe(gate[key][0].set)
            assert gate[key][1].wait(40)
        return close(owner, **kwargs)

    def preparing(owner):
        if owner.task.id == f.parent and (not source or gate[f.parent][0].is_set()):
            staged.append(owner)
            assert owner is picked[0].selected and not owner.join_pending
            assert all(w.task.done() and not w.failures and w not in f.org._native_task_users
                       and w not in queue._native_work and w.released for w in producers.values())
        return prepare(owner)

    async def waiting(work, future):
        if work.item[1] == f.parent and work.selected and not picked:
            assert {w for w, _ in work.selected.join_pending} == set(producers.values())
            assert future in [w.task for w in producers.values()] and not future.done()
            picked.append(work)
            entered.set()
        return await wait(work, future)

    with patch.object(TaskInvocation, 'close', closing_member), patch.object(TaskInvocation, 'prepare', preparing), \
            patch.object(queue, '_join_native', waiting):
        try:
            if source:
                # Finish a fast fanout before the source which allocated it
                # has closed. The returning work has the same task key.
                f.permits.release()
                await asyncio.wait_for(gate[f.parent][0].wait(), 25)
                task = f.db.get_task(f.parent)
                f.step, f.previous = task.orchestration_step_count, task.current_session_id
                assert f.step == 3 and f.entries[-1][:3] == ('delegate', f.parent, f.previous)
                f.members = json.loads(task.active_fanout)['children_ids']
                f.sibling, worker = f.members
                assert f.db.get_task(worker).assigned_agent == WORKER and not f.children
                f.children.append(worker)
                f.permits.release()
                assert await asyncio.wait_for(f.retired.get(), 25) == f.sibling
                assert f.db.get_task(f.sibling).status == 'completed'
                assert not queue.untagged_pending('scratch', f.parent)
                _settled(f, f.db.get_task(f.sibling).current_session_id)
                gate[worker] = asyncio.Event(), threading.Event()
                keys.append(worker)
                before += 1
            for index, key in enumerate(keys):
                if source and not index:
                    continue
                f.permits.release()
                await asyncio.wait_for(gate[key][0].wait(), 25)
                assert f.db.get_task(key).status == 'completed'
                assert queue.untagged_pending('scratch', f.parent) == bool(index)
            producers = {w.item[1]: w for w in queue._native_work}
            assert set(producers) == set(keys)
            f.permits.release()
            await asyncio.wait_for(entered.wait(), 25)
            assert set(queue._native_work) == set(f.org._native_task_users) == {*producers.values(), picked[0]}
            assert not queue._pending_counts and f.takes.count(f.parent) == before + 1
            order = keys if f.variant.endswith('-first') else keys[::-1]
            for key in order:
                assert not staged and picked[0] in queue._native_work and not picked[0].task.done()
                _fanout_parked(f)
                gate[key][1].set()
                assert await asyncio.wait_for(f.retired.get(), 25) == key
                work = producers[key]
                assert work.task.done() and work.released and not work.failures
                _settled(f, work.invocation.session_id)
            assert await asyncio.wait_for(f.retired.get(), 40) == f.parent
        finally:
            for _, permission in gate.values():
                permission.set()
        if f.errors:
            raise f.errors[0]
        assert staged == [picked[0].invocation] and staged[0] is picked[0].selected
        assert f.puts == f.takes and f.takes.count(f.parent) == before + 1 and not f.consumptions
        assert not f.actions and f.entries[-1][:2] == ('done', f.parent)
        _idle(f)
        print('EARLY three consumers', f.mode, f.members, order, staged[0].identity, flush=True)


def _tick_contention(stack: ExitStack, f: Any):
    """Hold the selecting view until the real first heartbeat contends."""
    from runtime.daemon.dispatcher import Dispatcher
    from runtime.infrastructure.async_work import joined_thread
    from runtime.workflows import recovery

    loop, here = asyncio.get_running_loop(), threading.get_ident()
    tick, heartbeat, classify = f.queue._heartbeat, Dispatcher.heartbeat, recovery.classify_task
    start, entered, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
    unlock = threading.Event()
    selector, observed, callers, fresh = [], [], [], []

    async def gate(work):
        if work.item[1] == f.parent:
            observed.append((work, asyncio.current_task()))
            await start.wait()
        await tick(work)

    def dispatch(dispatcher, slug, task_id, owner, *, attachment):
        if task_id != f.parent:
            return heartbeat(dispatcher, slug, task_id, owner, attachment=attachment)
        assert attachment is f.org and owner is observed[0][0].owner
        callers.append(threading.get_ident())
        try:
            return heartbeat(dispatcher, slug, task_id, owner, attachment=attachment)
        finally:
            loop.call_soon_threadsafe(finished.set)

    def classified(db, task_id, **kwargs):
        if task_id != f.parent or threading.get_ident() not in callers or finished.is_set():
            return classify(db, task_id, **kwargs)
        assert db is f.db
        # Dispatcher checks on entry. The mutation then independently
        # authenticates the same owner inside the write transaction.
        assert db._lock._is_owned() == bool(fresh)
        if fresh:
            assert db.in_transaction
        else:
            loop.call_soon_threadsafe(entered.set)
        result = classify(db, task_id, **kwargs)
        fresh.append(result.kind)
        return result

    def pause():
        assert f.db._lock._is_owned()
        selector.append(threading.current_thread())
        assert unlock.wait(12), 'first heartbeat stalled the loop'

    def image():
        with closing(_reader(f)) as peer:
            peer.row_factory = sqlite3.Row
            peer.execute('BEGIN').close()
            task = dict(peer.execute('SELECT * FROM tasks WHERE id=?', (f.parent,)).fetchone())
            return task, [tuple(row) for table in ('workflow_task_ownership', 'task_results',
                                                  'task_completion_recoveries')
                          for row in peer.execute('SELECT * FROM ' + table + ' ORDER BY rowid')]

    def other_org():
        db = f.state.orgs['peer'].db
        assert db is not f.db and threading.get_ident() != here
        row = db.insert_audit_log('other', 'peer', 'independent_commit', {})
        with closing(sqlite3.connect(db.db_path.as_uri() + '?mode=ro', uri=True)) as peer:
            assert peer.execute('SELECT action FROM audit_log WHERE id=?', (row,)).fetchone() == ('independent_commit',)
        return row

    async def challenge():
        before, evidence = image()
        start.set()
        try:
            await asyncio.wait_for(entered.wait(), 8)
            ident, = callers
            assert ident not in (here, selector[0].ident)
            lock = f.db._lock
            async with asyncio.timeout(5):
                while True:
                    with lock._metadata:
                        assert lock._owner is selector[0]
                        if ident in lock._waiters:
                            break
                    await asyncio.sleep(0)
            progress = asyncio.Event()
            loop.call_soon(progress.set)
            await progress.wait()
            row = await joined_thread(other_org)
            (work, task), = observed
            assert work in f.queue._native_work and work in f.org._native_task_users
            assert work.attachment is f.org and not work.task.done()
            for _ in range(2):
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done() and not finished.is_set()
            for close, reason in ((f.org.close, 'native_tasks_in_flight'),
                                  (f.queue.assert_native_idle, 'native_task_drain_incomplete')):
                try:
                    close()
                except RuntimeError as exc:
                    assert reason in str(exc), exc
                else:
                    raise AssertionError('premature close')
            with lock._metadata:
                assert lock._owner is selector[0] and ident in lock._waiters
        finally:
            unlock.set()
        await asyncio.wait_for(finished.wait(), 10)
        await asyncio.gather(task, return_exceptions=True)
        assert task.cancelled() and work.tick_returned and not work.task.done()
        assert callers == [ident] and fresh == ['seq_source_wait_set'] * 2
        after, current = image()
        assert {key for key in before if before[key] != after[key]} == {'last_heartbeat', 'updated_at'}
        assert evidence == current
        print('EARLY first tick', f.mode, here, selector[0].ident, ident, row, 'joined after cancellation', flush=True)

    stack.enter_context(patch.object(f.queue, '_heartbeat', gate))
    stack.enter_context(patch.object(Dispatcher, 'heartbeat', dispatch))
    stack.enter_context(patch.object(recovery, 'classify_task', classified))
    stack.callback(unlock.set)
    return pause, challenge


def _last_slot(stack: ExitStack, f: Any, child: str):
    """The only slot besides the producer and a held worker must return."""
    from concurrent.futures import ThreadPoolExecutor
    from runtime.daemon.dispatcher import Dispatcher
    from runtime.orchestrator.canonical_roster import canonical_roster

    loop = asyncio.get_running_loop()
    pool = stack.enter_context(ThreadPoolExecutor(max_workers=3))
    stack.enter_context(patch.object(loop, '_default_executor', pool))
    tick, dispatch = f.queue._heartbeat, Dispatcher.heartbeat
    selecting, parent_tick, spare, submitted, returned = (asyncio.Event() for _ in range(5))
    allow_tick = asyncio.Event()
    release, unpark = threading.Event(), threading.Event()
    slots = {}

    async def gate(work):
        if work.item[1] == child:
            await allow_tick.wait()
            # _heartbeat submits before its first suspension.
            loop.call_soon(submitted.set)
        await tick(work)

    def heartbeat(dispatcher, slug, task_id, owner, *, attachment):
        assert attachment is f.org
        dispatch(dispatcher, slug, task_id, owner, attachment=attachment)
        if task_id == f.parent:
            loop.call_soon_threadsafe(parent_tick.set)
        elif task_id == child:
            slots['tick'] = threading.get_ident()
            loop.call_soon_threadsafe(returned.set)

    def selected():
        assert not f.db._lock._is_owned() and not f.org.orchestrator._team_moves.gate._is_owned()
        slots['selection'] = threading.get_ident()
        loop.call_soon_threadsafe(selecting.set)
        assert release.wait(20)

    def hold():
        slots['held'] = threading.get_ident()
        loop.call_soon_threadsafe(spare.set)
        assert unpark.wait(20)

    def acquire():
        with canonical_roster(f.root), f.org.orchestrator._team_moves.gate, f.db._lock:
            assert threading.get_ident() == slots['selection']
        with f.queue._admission_lock:
            assert len(f.queue._native_work) == 2

    async def challenge(producer_thread):
        await asyncio.wait_for(parent_tick.wait(), 10)
        await asyncio.wait_for(selecting.wait(), 10)
        parked = loop.run_in_executor(None, hold)
        try:
            await asyncio.wait_for(spare.wait(), 10)
            assert len({slots['held'], slots['selection'], producer_thread}) == 3
            allow_tick.set()
            await asyncio.wait_for(submitted.wait(), 5)
            assert not returned.is_set()
            release.set()
            await asyncio.wait_for(returned.wait(), 10)
            assert slots['tick'] == slots['selection']
            await asyncio.wait_for(loop.run_in_executor(None, acquire), 10)
            print('EARLY last slot', f.mode, producer_thread, slots, flush=True)
        finally:
            unpark.set()
            await parked

    stack.enter_context(patch.object(f.queue, '_heartbeat', gate))
    stack.enter_context(patch.object(Dispatcher, 'heartbeat', heartbeat))
    stack.callback(unpark.set)
    stack.callback(release.set)
    return selected, challenge


async def _closing_join(shell: dict, f: Any, child: str) -> None:
    """Let a second consumer encounter the producer before its actual retirement."""
    from runtime.daemon.queue import _NativeWork
    from runtime.orchestrator import task_pause
    from runtime.orchestrator.ordinary_return import _Dispatch
    from runtime.orchestrator.task_pause import TaskInvocation

    loop = asyncio.get_running_loop()
    close, prepare, join = TaskInvocation.close, TaskInvocation.prepare, _Dispatch.completed_join
    arrived = [asyncio.Event() for _ in range(3)]
    proceed = [threading.Event() for _ in range(3)]
    selected, held, prepared = [], [], []
    encountered = asyncio.Event()
    first = -1 if f.variant.endswith('-live') else int(f.variant.endswith('release'))
    base = f.takes.count(f.parent)
    prior_manager = f.prior in PRIOR_OVERLAP
    retired_first = f.variant.endswith(('-retired', '-lost-disposition')) or f.prior in ('release-first', 'feedback-release')
    subscribed, selecting = asyncio.Event(), asyncio.Event()
    resume_selection = threading.Event()
    from runtime.daemon.dispatcher import Dispatcher
    select, wait = Dispatcher.select_join, f.queue._join_native

    def inspect_take(dispatcher, task, overlap, *, attachment):
        if task == f.parent:
            assert attachment is f.org and overlap == (producer,)
            assert threading.get_ident() != loop_thread and not f.db._lock._is_owned()
            loop.call_soon_threadsafe(selecting.set)
            if retired_first:
                assert resume_selection.wait(30)
                assert producer.task.done()
                assert bool(producer.released) == (f.variant != 'ordinary-lost-disposition')
        chosen = select(dispatcher, task, overlap, attachment=attachment)
        if task == f.parent and last_slot:
            after_selection()
        return chosen

    async def observe_wait(work, future):
        if work.item[1] == f.parent and future is producer.task:
            assert work.attachment is f.org and work in f.org._native_task_users
            assert work in f.queue._native_work and work.selected is selected[0]
            assert work.selected.join_owner and not work.selected.prepare_complete
            assert producer.task.done() == retired_first
            subscribed.set()
        return await wait(work, future)

    def pause(owner: Any, stage: int) -> None:
        assert not f.db._lock._is_owned() and not owner.orch._team_moves.gate._is_owned()
        loop.call_soon_threadsafe(arrived[stage].set)
        assert proceed[stage].wait(35)

    def before_removal(owner: Any, **kwargs: Any) -> None:
        if owner.task.id == child:
            held.append(owner)
            pause(owner, -1)
        release_live(owner, **kwargs)

    def lost_disposition(work: Any) -> None:
        dispatch(work)
        if work.item[1] == child:
            # Lose only the positive disposition, after both actual removals.
            assert work.released and work.invocation is held[0]
            work.released = None

    async def failed_teardown(work: Any) -> None:
        try:
            await heartbeat(work)
        except asyncio.CancelledError:
            if work.item[1] != child:
                raise
            assert work.tick_returned and work.released
            raise OSError('private retirement failure') from None

    def gated(owner: Any, **kwargs: Any) -> dict:
        if owner.task.id != child:
            return close(owner, **kwargs)
        if first != -1:
            held.append(owner)
        producer_threads.append(threading.get_ident())
        pause(owner, 0)
        disposition = close(owner, **kwargs)
        assert disposition['removed'] and disposition['invocation']['id'] == owner.identity
        pause(owner, 1)
        return disposition

    def deciding(proof: Any, *args: Any, **kwargs: Any) -> Any:
        invocation = kwargs.get('invocation', args[-1] if args else None)
        if proof.source == f.parent and invocation is not None:
            assert f.db._lock._is_owned() and threading.get_ident() != loop_thread
            selected.append(invocation)
            loop.call_soon_threadsafe(encountered.set)
            if first_tick and len(selected) == 1:
                pause_tick()
        return join(proof, *args, **kwargs)

    def stage(owner: Any) -> None:
        if owner.task.id == f.parent:
            prepared.append(owner)
            assert producer.task.done() and not producer.failures and producer not in f.queue._native_work
            assert producer not in f.org._native_task_users and owner.join_owner and owner is selected[0]
        return prepare(owner)

    loop_thread = threading.get_ident()
    with patch.object(TaskInvocation, 'close', gated), patch.object(TaskInvocation, 'prepare', stage), \
            patch.object(_Dispatch, 'completed_join', deciding), ExitStack() as capture:
        producer_threads = []
        first_tick = f.variant == 'early-tick'
        last_slot = f.variant == 'ordinary-last-slot'
        if first_tick:
            pause_tick, challenge_tick = _tick_contention(capture, f)
        if last_slot:
            after_selection, challenge_slot = _last_slot(capture, f, child)
        if first == -1:
            release_live = task_pause.release_live
            capture.enter_context(patch.object(task_pause, 'release_live', before_removal))
        if f.variant == 'ordinary-lost-disposition':
            dispatch = _NativeWork.dispatch
            capture.enter_context(patch.object(_NativeWork, 'dispatch', lost_disposition))
        if f.variant == 'early-failed-retirement':
            heartbeat = f.queue._heartbeat
            capture.enter_context(patch.object(f.queue, '_heartbeat', failed_teardown))
        capture.enter_context(patch.object(Dispatcher, 'select_join', inspect_take))
        capture.enter_context(patch.object(f.queue, '_join_native', observe_wait))
        try:
            f.permits.release()
            for cut in range(min(first, 0), 2):
                await asyncio.wait_for(arrived[cut].wait(), 25)
                owner, = held
                ordinary = prior_manager or f.variant.startswith('ordinary-') or f.variant == 'pipeline-close'
                assert owner.owner == ('ordinary' if ordinary else 'recovery')
                assert (owner.store._live.get(owner.identity) is owner) == (cut == -1)
                if cut >= 0:
                    assert owner.identity not in owner.store._live
                assert owner.orch._team_moves._reservations[owner.identity] is owner.move_reservation
                assert owner.move_reservation.owner_live and owner.move_reservation.quiescent
                assert not owner.move_reservation.cleanup_failed
                assert all(owner.move_reservation.repository_obligations.values())
                journal = _watermark(f)['journal']
                if cut <= 0:
                    entry, = journal
                    assert (entry['id'], entry['session_id'], entry['phase']) == (
                        owner.identity, owner.session_id, 'result_processing')
                    producer, = [work for work in f.queue._native_work if work.item[1] == child]
                    assert producer.item[1] == child and producer.attachment is f.org
                    assert producer.invocation is owner and producer.released is None
                    if owner.owner == 'recovery':
                        # Conversion retires the original promise. Recovery owns
                        # the materialized journal entry, never a second split.
                        proof = entry['context']['recovery_return']
                        assert proof == owner.recovery_proof and proof['deadline_at'] is not None
                        assert (proof['origin_session_id'], proof['recovery_session_id']) == (
                            f.origin, owner.session_id)
                        assert not any(i == owner.identity or sid in (f.origin, owner.session_id)
                                       for i, sid in owner.store._promises)
                    else:
                        assert (owner.identity, owner.session_id) in owner.store._promises
                    if cut == 0 and first == -1:
                        assert subscribed.is_set() and not f.queue._pending_counts
                        if owner.owner == 'recovery':
                            assert f.committed == _child_snapshot(shell, f, child, 'removed-live')
                    elif owner.owner == 'recovery':
                        f.committed = _child_snapshot(shell, f, child, 'closing')
                        _check_consumption(f, child)
                    elif prior_manager:
                        _fanout_parked(f)
                        assert f.db.get_task(child).note == 'agent session failed (rc=7)'
                        assert f.takes.count(child) == 2
                        if f.prior in PRIOR_FEEDBACK:
                            # The wrong-link decision committed feedback, never a child.
                            post, = f.bound_posts
                            result, = f.feedback_writes
                            assert f.entries[-1][:3] == ('inner-delegate', child, post['session_id'])
                            assert f.entries[-1][3] < result and not f.db.get_children(child)
                            assert f.db.get_task(child).current_session_id == owner.session_id != post['session_id']
                        else:
                            assert f.entries[-1][:2] == ('inner', f.inner)
                        assert f.puts.count(f.parent) == 4 and not f.consumptions and not f.launches
                    elif f.variant == 'pipeline-close':
                        assert f.entries[-1][:2] == ('last-inner', child)
                        assert f.sibling not in f.takes and f.db.get_task(f.sibling).status == 'completed'
                        assert len(f.consumptions) == 1 and len(f.launches) == 2
                    else:
                        assert not f.consumptions and not f.launches and f.entries[-1][1] == child
                    if cut == -1 or first != -1:
                        assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
                else:
                    assert not journal and (owner.identity, owner.session_id) not in owner.store._promises
                if cut == first:
                    f.permits.release()
                    await asyncio.wait_for(selecting.wait(), 20)
                    if not retired_first:
                        await asyncio.wait_for(encountered.wait(), 20)
                        if first_tick:
                            await challenge_tick()
                        if last_slot:
                            await challenge_slot(producer_threads[0])
                        await asyncio.wait_for(subscribed.wait(), 20)
                    assert f.takes.count(f.parent) == base + 1 and not f.queue._pending_counts
                    assert not f.queue._queue.qsize() and not f.deliveries
                    print('EARLY parent took', f.mode, child, owner.identity, 'cut', cut, flush=True)
                assert not prepared and f.db.get_task(f.parent).block_kind == 'delegated'
                assert not any(e['action'] == 'task_native_launch_boundary' and e['payload']['kind'] == 'refused'
                               for e in f.db.get_audit_logs(f.parent))
                proceed[cut].set()
            if retired_first:
                await asyncio.wait_for(asyncio.shield(producer.task), 25)
                assert producer not in f.org._native_task_users and producer not in f.queue._native_work
                assert not prepared and not selected and not producer.failures
                resume_selection.set()
                await asyncio.wait_for(subscribed.wait(), 20)
                assert encountered.is_set()
        finally:
            resume_selection.set()
            for permission in proceed:
                permission.set()
        returned = [await asyncio.wait_for(f.retired.get(), 45) for _ in range(2)]
        if f.errors:
            raise f.errors[0]
        assert sorted(returned) == sorted((child, f.parent)) and f.takes.count(f.parent) == base + 1
        tail, = [tail for record, tail in f.tails if record is owner]
        assert not tail['failed'] and tail['cleanup'].kind == 'safe'
        assert tail['close_disposition']['removed'] and tail['release_disposition']['removed']
        assert tail['release_disposition']['owner_id'] == owner.identity
        if f.variant in LOST_RETIREMENT:
            await asyncio.wait_for(f.queue._queue.join(), 5)
            assert not prepared and f.actions == ['done'] and f.puts == f.takes
            parent, = [work for work in f.queue._native_work if work.item[1] == f.parent]
            assert parent.task.done() and parent.selected is selected[0] and parent.run is None
            assert [str(e) for e in parent.failures] == ['native_join_retirement_unconfirmed']
            users = {parent}
            if f.variant == 'early-failed-retirement':
                assert producer.released and [str(e) for e in producer.failures] == ['private retirement failure']
                users.add(producer)
            else:
                assert producer.released is None and not producer.failures
            assert f.queue._native_work == f.org._native_task_users == users
            assert _settled(f, owner.session_id) is tail and not _watermark(f)['journal']
            assert not owner.store._live and not owner.store._promises
            assert not owner.orch._team_moves._reservations
            with closing(_reader(f)) as peer:
                assert peer.execute("SELECT block_kind,current_session_id,orchestration_step_count FROM tasks WHERE id=?",
                                    (f.parent,)).fetchone() == ('delegated', f.previous, f.step)
                assert not peer.execute("SELECT id FROM audit_log WHERE task_id=? AND (action='fanout_join' OR "
                    "(action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'))",
                    (f.parent,)).fetchall()
            with patch.object(f.db, 'close', wraps=f.db.close) as closing_db:
                try:
                    f.org.close()
                except RuntimeError as exc:
                    assert 'native_tasks_in_flight' in str(exc)
                else:
                    raise AssertionError('unconfirmed retirement permitted close')
                closing_db.assert_not_called()
            f.retained_failure = parent
            print('EARLY retained', f.mode, owner.identity, 'no price, claim, join or debit', flush=True)
            return
        assert prepared == [selected[0]] and all(current is selected[0] for current in selected)
        assert prepared[0].admitted and prepared[0].attempt_committed
        if prior_manager:
            assert f.entries[-1][:3] == ('delegate', f.parent, prepared[0].session_id)
            assert f.actions == ['done'] and f.puts == [*f.takes, f.children[0]]
            assert producer.tick_returned and not producer.failures and producer.released
            assert producer not in f.queue._native_work and producer not in f.org._native_task_users
            assert _settled(f, owner.session_id) is tail
            _idle(f)
            print('EARLY prior join', f.mode, child, owner.identity, prepared[0].identity, flush=True)
            return
        assert f.entries[-1][0] == 'done' and not f.actions and f.puts == f.takes
        assert _settled(f, owner.session_id) is tail
        if owner.owner == 'recovery':
            assert f.committed == _child_snapshot(shell, f, child, 'retired')
            assert f.launches == [f.origin, owner.session_id]
        shell['check_usage'](f, 'early ' + f.mode)
        _idle(f)
        print('EARLY same take survived', f.mode, owner.identity, prepared[0].identity, flush=True)


async def _producer_tail(f: Any) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation
    parent = f.scenario == 'manager-tail'
    key = f.parent if parent else f.children[0]
    bridge = f.org.orchestrator._workflow_continuation
    loop = asyncio.get_running_loop()
    close = TaskInvocation.close
    arrived = [asyncio.Event(), asyncio.Event()]
    proceed = [threading.Event(), threading.Event()]
    held = []

    def pause(owner: Any, stage: int) -> None:
        assert not f.db._lock._is_owned() and not owner.orch._team_moves.gate._is_owned()
        loop.call_soon_threadsafe(arrived[stage].set)
        assert proceed[stage].wait(30)

    def gated(owner: Any, **kwargs: Any) -> dict:
        if owner.task.id != key:
            return close(owner, **kwargs)
        held.append(owner)
        pause(owner, 0)
        outcome = close(owner, **kwargs)
        assert outcome['removed']
        pause(owner, 1)
        return outcome

    with patch.object(TaskInvocation, 'close', gated):
        try:
            f.permits.release()
            await asyncio.wait_for(arrived[0].wait(), 20)
            owner, = held
            if f.errors:
                raise f.errors[0]
            if parent:
                # Let the child actually finish while the manager's own close
                # is still outstanding. The original wake keeps its fast path.
                assert f.entries[-1][:2] == ('delegate', key)
                f.publish.reset_mock()
                f.child_wake.reset_mock()
                f.wake.reset_mock()
                f.permits.release()
                assert await asyncio.wait_for(f.retired.get(), 20) == f.children[0]
                if f.errors:
                    raise f.errors[0]
                _settled(f, f.entries[-1][2])
            original = _queued_return(f)
            assert not original.repair and original.identity[11][0] == f.children[0]
            assert f.db.get_task(f.children[0]).status == 'completed'
            for stage in (0, 1):
                await asyncio.wait_for(arrived[stage].wait(), 10)
                assert not f.org.sessions.iter_active() and not f.db._task_pause_store._live
                assert f.handles[owner.session_id].poll() is not None
                assert owner.native_terminal_capture['receipt']['quiescent']
                assert owner.orch._team_moves._reservations[owner.identity] is owner.move_reservation
                assert all(owner.move_reservation.repository_obligations.values())
                state = _watermark(f)
                assert [e['id'] for e in state['journal']] == ([] if stage else [owner.identity])
                attempts = _attempts(f)
                start = time.monotonic_ns()
                await _periodic(f)
                records = [r for r in bridge._return_trace if r[0] >= start]
                assert records and all(r[1:3] == ('select', 'producer') for r in records), records
                _no_entry(f, state, attempts, takes=0)
                assert _queued_return(f) is original
                print('PRODUCER blocked repair', key, 'closed', stage, 'observations', len(records), flush=True)
                proceed[stage].set()
        finally:
            for gate in proceed:
                gate.set()
            assert await asyncio.wait_for(f.retired.get(), 30) == key
    _idle(f)
    assert not f.errors and f.entries[-1][:2] == ('child', f.children[0])
    _settled(f, owner.session_id)
    assert _queued_return(f) is original


def _outer_waiting(f):
    outer, sibling, task = (f.db.get_task(key) for key in (f.outer, f.sibling, f.parent))
    assert task.task_type == 'task' and task.parent_task_id == sibling.parent_task_id == f.outer
    assert sibling.status == 'completed' and outer.orchestration_step_count == 1
    assert outer.status == 'in_progress' and outer.block_kind == 'delegated'
    assert json.loads(outer.active_fanout)['children_ids'] == [f.sibling, f.parent]
    assert not any(e['action'] == 'fanout_join' for e in f.db.get_audit_logs(f.outer))
    assert not any(item[1] == f.outer for item in f.queue._queue._queue)


def _saturated_image(f: Any) -> list:
    child, = f.children
    stat = f.db_path.stat()
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        rows = peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? "
            "AND action='task_native_launch_boundary' ORDER BY id", (child,)).fetchall()
        status, = peer.execute('SELECT status,orchestration_step_count,current_session_id,note,completed_at '
                               'FROM tasks WHERE id=?', (child,)).fetchall()
    assert status[:3] == ('failed', 0, None) and status[4]
    assert status[3].startswith('launch_refused: bounded_admission; attempts=3; first_stage=native_admission;')
    assert all(actor == WORKER for _, actor, _ in rows)
    payloads = [json.loads(raw) for _, _, raw in rows]
    assert [p['count'] for p in payloads] == [1, 2, 3, 3]
    assert all(p['kind'] == 'refused' and p['disposition'] == 'bounded_admission'
               and p['refusal']['exception_class'] == 'JournalCapacity'
               and p['first_cause'] == payloads[0]['refusal'] for p in payloads)
    assert all(len({p[k] for p in payloads}) == 4 for k in ('attempt_id', 'invocation_id', 'session_id'))
    assert len({p['logical_owner'] for p in payloads}) == 1
    print('SPENT real 1,2,3,3', f.phase, stat.st_dev, stat.st_ino,
          hashlib.sha256(repr(rows).encode()).hexdigest(), flush=True)
    return [stat.st_dev, stat.st_ino, list(status), [list(row) for row in rows]]


def _observe_retry_population(stack: ExitStack, f: Any) -> None:
    """Compare both projections with the original spawn transaction's population."""
    from runtime.orchestrator.ordinary_return import _RetryRead
    from runtime.workflows.sequential_history import _sql_budgets

    spawn = f.db._retry_spawn_check
    execute = _RetryRead.execute
    before = {}
    f.retry_reads = []
    f.prior_reads = []
    earlier = {}

    def spawning(parent, children, *args, **kwargs):
        local = f.variant in ('prior-retry', 'retry-stop')
        predecessor = getattr(f, 'older', None) if local else f.remote
        if local and parent == f.parent and not predecessor and any(c.assigned_agent == WORKER for c in children):
            assert f.db._lock._is_owned() and f.conn.in_transaction
            with closing(_reader(f)) as peer:
                earlier[parent, WORKER] = peer.execute("SELECT id FROM tasks WHERE parent_task_id=? "
                    "AND assigned_agent=? AND status='failed'", (parent, WORKER)).fetchall()
                assert earlier[parent, WORKER] == []
        if parent == f.parent and predecessor and any(child.revisit_of_task_id == predecessor for child in children):
            assert f.db._lock._is_owned() and f.conn.in_transaction
            with closing(_reader(f)) as peer:
                peer.execute('BEGIN')
                rows = peer.execute('SELECT id,assigned_agent,status,revisit_of_task_id FROM tasks '
                                    'WHERE parent_task_id=?', (parent,)).fetchall()
                assert not set(c.id for c in children).intersection(key for key, *_ in rows)
                for child in children:
                    before[parent, child.assigned_agent] = sorted(
                        key for key, agent, state, _ in rows if agent == child.assigned_agent and state == 'failed')
                before[parent,] = sorted(edge for *_, edge in rows if edge is not None)
                if f.loss == 'join-capacity' and f.scenario == 'recovered-last':
                    assert before[parent, 's3_alt'] == before[parent,] == ['older-failure']
        return spawn(parent, children, *args, **kwargs)

    def reading(reader, sql, args=()):
        if (args not in before or getattr(f, 'damaged', None) or not sql.startswith((
                'SELECT id FROM tasks WHERE parent_task_id=', 'SELECT revisit_of_task_id FROM tasks WHERE '))):
            return execute(reader, sql, args)
        conn = reader.connection
        reads = []

        class Observed(sqlite3.Cursor):
            def execute(self, query, parameters=()):
                owner, meter = _sql_budgets.get()[-1]
                assert owner is conn is f.conn and meter is reader.budget
                assert conn.in_transaction and f.db._lock._is_owned()
                reads.append((query, parameters))
                return super().execute(query, parameters)

        view = SimpleNamespace(cursor=lambda: conn.cursor(factory=Observed), in_transaction=conn.in_transaction)
        with patch.object(reader, 'connection', view):
            rows = execute(reader, sql, args)
        (_, _), (sizes, paid), (query, actual) = reads
        assert sizes.startswith('SELECT length(') and sizes.endswith(' FROM (' + query + ')')
        assert paid == actual and actual[:len(args)] == args
        if args in earlier and f.older in actual[len(args):]:
            assert sorted(actual[len(args):]) == sorted([f.older, *f.children])
            assert [tuple(row) for row in rows] == earlier[args]
            f.prior_reads.append(args)
            return rows
        allocation = (f.children if f.variant in ('prior-retry', 'retry-stop') else
                      f.members if f.scenario in RECOVERED_FANOUT else [f.children[0],
                      f.next_leg if f.scenario == 'recovered-then' else f.sibling])
        assert sorted(actual[len(args):]) == sorted(allocation), (actual, allocation)
        assert sorted(row[0] for row in rows) == before[args], (args, rows, before)
        f.retry_reads.append(args)
        return rows

    stack.enter_context(patch.object(f.db, '_retry_spawn_check', spawning))
    stack.enter_context(patch.object(_RetryRead, 'execute', reading))
    f.retry_before = before


async def _retired_retry(f: Any) -> None:
    """A proposed edge in the new batch cannot retire a prior failure at spawn."""
    from runtime.infrastructure.db.tasks import InvalidLineage
    from runtime.models import TaskRecord

    submit = f.db.try_delegate_many
    old = 'older-failure'
    stamp = datetime.now(timezone.utc)
    with f.db._lock, f.conn:
        f.conn.execute('BEGIN IMMEDIATE').close()
        for key, status, prior in ((old, 'failed', None), ('older-retry', 'completed', old)):
            f.db._insert_task_uncommitted(TaskRecord(id=key, parent_task_id=f.parent, assigned_agent='s3_alt',
                task_type='subtask', brief='Earlier work', status=status, completed_at=stamp, revisit_of_task_id=prior))
    assert f.db.verify_retry_link(f.parent, 's3_alt', None) == InvalidLineage('retry_link_required')
    losses = []

    def submit_pair(parent, build, **kwargs):
        assert parent == f.parent
        baseline = _watermark(f), len(f.puts)

        def unresolved():
            # Transaction-local cut. The real refusal must roll back this
            # missing retirement along with any tentative allocations.
            with closing(f.conn.execute("UPDATE tasks SET revisit_of_task_id=NULL WHERE id='older-retry'")) as cur:
                assert cur.rowcount == 1
            batch = build()
            linked, peer = batch['children']
            assert linked.revisit_of_task_id == f.remote
            peer.assigned_agent, peer.revisit_of_task_id = 's3_alt', old
            return batch

        losses.append(submit(parent, unresolved, **kwargs))
        assert losses == [InvalidLineage('retry_link_required')]
        assert baseline == (_watermark(f), len(f.puts))
        assert f.db.get_task('older-retry').revisit_of_task_id == old
        return submit(parent, build, **kwargs)

    with patch.object(f.db, 'try_delegate_many', submit_pair):
        await _advance(f, 'delegate')
    assert losses == [InvalidLineage('retry_link_required')]
    print('RETRY unresolved before allocation, rollback and retained earlier edge', f.mode, flush=True)


def _prior_damage(f: Any) -> dict:
    """Displace exactly one earlier fact. Keep the current delegation and charge key."""
    duplicate = ('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) '
                 'SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE id=?')
    cases = {}
    for label, key in (('spawn', f.spawn_id), ('join', f.old_join)):
        cases['missing-' + label] = ('DELETE FROM audit_log WHERE id=?', (key,))
        cases['foreign-' + label] = ("UPDATE audit_log SET agent='foreign' WHERE id=?", (key,))
        cases['duplicate-' + label] = (duplicate, (key,))
        cases['late-' + label] = ('UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) WHERE id=?', (key,))
        cases['swapped-' + label] = ("UPDATE audit_log SET payload=json_set(payload,'$.children_ids[0]',?,"
                                     "'$.children_ids[1]',?) WHERE id=?", (f.members[1], f.members[0], key))
    cases['byte-drift'] = ("UPDATE audit_log SET payload=json_set(payload,'$.context_markdown',"
                           "json_extract(payload,'$.context_markdown')||' ') WHERE id=?", (f.old_join,))
    if f.prior in PRIOR_DISPLAY:
        sid = f.db.get_task(f.sibling).current_session_id
        terminal = f.terminal_id if f.prior in PRIOR_FEEDBACK else f.failure_end
        cases['missing-current-end'] = ('DELETE FROM audit_log WHERE id=?', (terminal,))
        cases['foreign-current-end'] = ("UPDATE audit_log SET agent='other' WHERE id=?", (terminal,))
        # Bind the interval to a different SID. The binding itself is immutable.
        cases['displaced-binding'] = ("UPDATE tasks SET current_session_id='other' WHERE id=? AND current_session_id=?",
                                      (f.sibling, sid))
        cases['unexpected-current-post'] = ("INSERT INTO task_results(task_id,agent,session_id,created_at) "
                                            "VALUES(?,?,?,'now')", (f.sibling, MANAGER, sid))
        if f.prior in PRIOR_FEEDBACK:
            events, rows = f.pair_events, f.pair_rows
            prior, latest = rows[0][0], rows[-1][0]
            cases['displaced-feedback'] = ('UPDATE audit_log SET id=? WHERE id=?', (f.hole, events[4][0]))
            cases['post-terminal'] = ('UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) WHERE id=?',
                                      (events[4][0],))
            cases['feedback-step'] = ("UPDATE audit_log SET payload=json_set(payload,'$.step_number',0) "
                                      "WHERE id=?", (events[4][0],))
            cases['feedback-actor'] = ('UPDATE audit_log SET agent=? WHERE id=?', (MANAGER, events[4][0]))
            cases['feedback-action'] = ("UPDATE audit_log SET payload=json_set(payload,'$.decision.action','done') "
                                        "WHERE id=?", (events[4][0],))
            cases['feedback-foreign'] = ('UPDATE audit_log SET task_id=? WHERE id=?', (f.carrier, events[4][0]))
            cases['feedback-owner'] = ("UPDATE tasks SET task_type='subtask' WHERE id=?", (f.sibling,))
            cases['earlier-result'] = ('UPDATE task_results SET id=-1 WHERE id=?', (rows[1][0],))
            cases['other-delegate'] = ("UPDATE audit_log SET payload=json_set(payload,'$.decision.agent',?) "
                                       "WHERE id=?", (MANAGER, events[3][0]))
            for name, event in zip(('start', 'end', 'report', 'delegate', 'feedback'), events[:5], strict=True):
                cases['missing-first-' + name] = ('DELETE FROM audit_log WHERE id=?', (event[0],))
                cases['duplicate-first-' + name] = (duplicate, (event[0],))
            for name, row in (('accepted', prior), ('display', latest)):
                cases['missing-' + name] = ('DELETE FROM task_results WHERE id=?', (row,))
                cases['duplicate-' + name] = ('INSERT INTO task_results(task_id,agent,session_id,status,confidence_score,'
                    'output_summary,decision_json,risks_flagged,created_at) SELECT task_id,agent,session_id,status,'
                    'confidence_score,output_summary,decision_json,risks_flagged,created_at FROM task_results WHERE id=?',
                    (row,))
            cases['other-post'] = ("UPDATE task_results SET session_id='other' WHERE id=?", (prior,))
            cases['other-binding'] = ("UPDATE audit_log SET payload=json_set(payload,'$.session_id','other') "
                                      "WHERE id=?", (events[0][0],))
            for column, value in (('agent', 'other'), ('task_id', f.carrier), ('session_id', 'other'),
                                  ('status', 'blocked'), ('learnings', 'extra'), ('duration_seconds', 0),
                                  ('token_count', 0), ('waiting_on_job_ids', '[]'), ('output_dir', 'extra'),
                                  ('local_ci', '{}'),
                                  ('confidence_score', 80), ('output_summary', 'different'), ('created_at', 'now'),
                                  ('risks_flagged', '{}'), ('decision_json', '{}'), ('verdict', 'APPROVE'),
                                  ('estimated_cost', 1)):
                cases['display-' + column] = (f'UPDATE task_results SET {column}=? WHERE id=?', (value, latest))
            if f.prior in PRIOR_REPEAT:
                cases['outside-worker-interval'] = ('UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) WHERE id=?',
                                                    (f.fourth_report,))
                cases['crossed-worker'] = ('UPDATE tasks SET current_session_id=? WHERE id=?',
                                           (f.db.get_task(f.children[0]).current_session_id, f.fourth))
                cases['rival-worker'] = (
                    "INSERT INTO tasks(id,parent_task_id,task_type,assigned_agent,team,brief,status,created_at,"
                    "updated_at,completed_at,session_timeout_seconds) SELECT 'TASK-extra',parent_task_id,task_type,"
                    "assigned_agent,team,brief,status,created_at,updated_at,completed_at,session_timeout_seconds "
                    "FROM tasks WHERE id=?", (f.fourth,))
            if f.prior in PRIOR_SAVED:
                cases['unexpected-assessment'] = ("UPDATE task_results SET decision_json=json_set(decision_json,"
                    "'$._manager_self_evaluation',json('{}')) WHERE task_id=?", (f.target,))
                cases['foreign-external'] = ("UPDATE task_results SET agent='other' WHERE task_id=?", (f.target,))
                cases['duplicate-external'] = ("INSERT INTO task_results(task_id,agent,session_id,status,"
                    "confidence_score,output_summary,decision_json,risks_flagged,created_at) SELECT task_id,agent,"
                    "'foreign',status,confidence_score,output_summary,decision_json,risks_flagged,created_at "
                    "FROM task_results WHERE task_id=?", (f.target,))
                cases['wrong-external-action'] = ("UPDATE task_results SET decision_json='{}' WHERE task_id=?", (f.target,))
                cases['consumed-external'] = ("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                    "SELECT task_id,agent,'orchestration_step','{}',created_at FROM task_results WHERE task_id=?",
                    (f.target,))
            if f.prior == 'marked-feedback':
                for position, event in (('first', events[4]), ('last', events[14])):
                    for field, value in (('version', 2), ('opportunity', 3), ('accepted_result_id', latest),
                                         ('accepted_session_id', 'other'), ('feedback_result_id', prior),
                                         ('error_code', 'unsupported_attachment_type')):
                        cases[position + '-' + field] = ("UPDATE audit_log SET payload=json_set(payload,"
                            "'$.attachment_correction." + field + "',?) WHERE id=?", (value, event[0]))
                    cases[position + '-unmarked'] = ("UPDATE audit_log SET payload=json_remove(payload,"
                        "'$.attachment_correction') WHERE id=?", (event[0],))
                    cases[position + '-time'] = ("UPDATE audit_log SET timestamp='now' WHERE id=?", (event[0],))
                cases['first-cost'] = ('UPDATE task_results SET estimated_cost=0 WHERE id=?', (rows[1][0],))
                cases['reused-display'] = ("UPDATE audit_log SET payload=json_set(payload,"
                    "'$.attachment_correction.feedback_result_id',?) WHERE id=?", (rows[1][0], events[14][0]))
            if f.prior == 'late-feedback':
                cases['foreign-trigger'] = ('UPDATE tasks SET parent_task_id=? WHERE id=?', (f.carrier, f.inner))
                cases['successor'] = ('UPDATE tasks SET parent_task_id=? WHERE id=?', (f.sibling, f.pipeline_legs[1]))
            if f.prior in PRIOR_DOUBLE:
                # Keep the carrier and both of its legs. A pending extra
                # would fail the current terminal check before allocation.
                cases['unassigned-settled'] = (
                    "INSERT INTO tasks(id,parent_task_id,task_type,assigned_agent,team,brief,status,created_at,"
                    "updated_at,completed_at) SELECT 'TASK-extra',parent_task_id,task_type,assigned_agent,team,"
                    "brief,status,created_at,updated_at,completed_at FROM tasks WHERE id=? AND status='completed' "
                    "AND parent_task_id=? AND completed_at IS NOT NULL", (f.triggers[1], f.sibling))
                cases['crossed-trigger'] = ('UPDATE tasks SET assigned_agent=? WHERE id=?',
                                            ('s3_review', f.triggers[0]))
                cases['missing-second-clear'] = ('DELETE FROM audit_log WHERE id=?', (f.clear_ids[1],))
                if f.prior in PRIOR_MIDDLE:
                    cases['premature-first-clear'] = ('UPDATE audit_log SET id=? WHERE id=?',
                                                       (f.trigger_gap, f.clear_ids[0]))
                    if f.prior == 'middle-wait':
                        cases['crossed-worker-resume'] = ('UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) '
                                                          'WHERE id=?', (f.y_resume,))
                        cases['orphan-worker-result'] = ("INSERT INTO task_results(task_id,agent,session_id,created_at) "
                                                         "VALUES(?,?,?,?)", (f.middle, WORKER, 'other', 'now'))
                        cases['foreign-worker-job'] = ("UPDATE jobs SET task_id=? WHERE id='JOB-999'", (f.sibling,))
                    cases['middle-agent'] = ("UPDATE tasks SET assigned_agent='s3_alt' WHERE id=?", (f.middle,))
            if f.prior in PRIOR_WAITS:
                wait = f.wait_events
                for label, entry in (('park', wait[3]), ('resume', wait[4])):
                    cases['missing-' + label] = ('DELETE FROM audit_log WHERE id=?', (entry[0],))
                    cases['foreign-' + label] = ("UPDATE audit_log SET agent='other' WHERE id=?", (entry[0],))
                cases['wrong-wait-session'] = ("UPDATE task_results SET session_id=? WHERE id=?",
                                                (f.pair_rows[0][2], f.wait_rows[0][0]))
                cases['bad-decision'] = ("UPDATE task_results SET decision_json=json_set(decision_json,"
                                         "'$.extra',1) WHERE id=?", (f.wait_rows[0][0],))
                cases['blocked-rejection'] = ("UPDATE task_results SET status='blocked' WHERE id=?", (prior,))
                cases['wrong-trigger'] = ("UPDATE audit_log SET payload=json_set(payload,'$.triggering_job_id',"
                                          "'JOB-901') WHERE id=?", (wait[4][0],))
                cases['unlisted-live'] = ("INSERT INTO jobs(id,task_id,agent_name,title,script_text,interpreter,"
                    "status,created_at) SELECT 'JOB-extra',id,assigned_agent,'test','','bash','running',created_at "
                    "FROM tasks WHERE id=?", (f.sibling,))
                for job in {wait[3][3]['blocking_job_ids'][0], wait[-2][3]['blocking_job_ids'][0]}:
                    cases['foreign-' + job] = ('UPDATE jobs SET task_id=? WHERE id=?', (f.parent, job))
                    cases['running-' + job] = ("UPDATE jobs SET status='running' WHERE id=?", (job,))
                if f.prior == 'wait-delayed':
                    cases['future-trigger'] = ("UPDATE audit_log SET payload=json_set(payload,'$.trigger',"
                        "'job_terminal','$.triggering_job_id','JOB-201') WHERE id=?", (wait[4][0],))
                    cases['foreign-trigger'] = ("UPDATE audit_log SET payload=json_set(payload,"
                        "'$.triggering_job_id','JOB-901') WHERE id=?", (wait[9][0],))
                    cases['missing-trigger'] = ("UPDATE audit_log SET payload=json_set(payload,"
                        "'$.triggering_job_id','JOB-902') WHERE id=?", (wait[9][0],))
                if f.prior in ('wait-again', 'wait-delayed'):
                    cases['crossed-resume'] = ('UPDATE audit_log SET payload=? WHERE id=?',
                                               (json.dumps(wait[9][3]), wait[4][0]))
                    cases['retained-first'] = ('UPDATE tasks SET blocked_on_job_ids=? WHERE id=?',
                                               (json.dumps(wait[3][3]['blocking_job_ids']), f.sibling))
            if f.prior in PRIOR_ALIASES:
                for key in ('prior', 'current'):
                    cases['missing-' + key] = (
                        "INSERT OR REPLACE INTO task_attribute_key_owners(rowid,key,definition_id,reserved_at) "
                        "SELECT rowid,'absent',definition_id,reserved_at FROM task_attribute_key_owners WHERE key=?",
                        (key,))
                cases['fabricated-alias'] = (
                    "INSERT OR REPLACE INTO task_attribute_definition_versions(rowid,definition_id,version,key,"
                    "type,name,constraints_json,recorded_at,description,archived_at) SELECT rowid,definition_id,1,"
                    "'current',type,name,constraints_json,recorded_at,description,archived_at "
                    "FROM task_attribute_definition_versions WHERE definition_id=? AND version=1", (f.alias_id,))
                cases['version-gap'] = (
                    "INSERT OR REPLACE INTO task_attribute_definition_versions(rowid,definition_id,version,key,"
                    "type,name,constraints_json,recorded_at,description,archived_at) SELECT rowid,definition_id,3,key,"
                    "type,name,constraints_json,recorded_at,description,archived_at "
                    "FROM task_attribute_definition_versions WHERE definition_id=? AND version=1", (f.alias_id,))
            if f.prior not in ('marked-feedback', 'late-feedback'):
                cases['forged-marker'] = ("UPDATE audit_log SET payload=json_set(payload,'$.attachment_correction',"
                    "json_object('version',1,'opportunity',1,'accepted_result_id',?,'accepted_session_id',?,"
                    "'feedback_result_id',?,'error_code','task_attachment_not_found')) WHERE id=?",
                    (prior, rows[0][2], latest, events[4][0]))
        elif f.prior != 'absent':
            cases['malformed-display'] = ("UPDATE task_results SET risks_flagged='{' WHERE task_id=?", (f.sibling,))
            cases['substituted-display'] = ('UPDATE task_results SET confidence_score=80 WHERE task_id=?', (f.sibling,))
            cases['foreign-display'] = ("UPDATE task_results SET agent='other' WHERE task_id=?", (f.sibling,))
            cases['duplicate-display'] = ('INSERT INTO task_results(task_id,agent,session_id,status,confidence_score,'
                'output_summary,decision_json,created_at) SELECT task_id,agent,session_id,status,confidence_score,'
                'output_summary,decision_json,created_at FROM task_results WHERE task_id=?', (f.sibling,))
    else:
        cases['lost-verdict'] = ('UPDATE task_results SET verdict=NULL WHERE task_id=?', (f.peer_worker,))
        cases['lost-zero'] = ('UPDATE task_results SET confidence_score=80 WHERE task_id=?', (f.peer_worker,))
        if f.prior != 'failed':
            cases['unresolved-twin'] = ("DELETE FROM audit_log WHERE task_id=? AND action='task_cancelled'", (f.older,))
            cases['other-control'] = ("UPDATE audit_log SET agent='other' WHERE task_id=? AND action='task_cancelled'",
                                      (f.older,))
        if hasattr(f, 'old_debits'):
            # In the mixed case these are X's receipts. W is unchanged.
            cases['debit-count'] = ("UPDATE audit_log SET payload=json_set(payload,'$.count',0) WHERE id=?",
                                    (f.old_debits[0],))
            cases['debit-cause'] = ("UPDATE audit_log SET payload=json_set(payload,'$.first_cause.stage','other') "
                                    "WHERE id=?", (f.old_debits[-1],))
            cases['post-control'] = (duplicate, (f.old_debits[0],))
    return cases


def _terminal_damage(f: Any) -> dict:
    """Each cut changes one writer fact, preserving the manager claim key."""
    key = f.sibling if f.variant in MANAGER_FAILURES else f.trigger
    cases = {'note': [("UPDATE tasks SET note='different' WHERE id=?",
                       (f.parent if f.variant in DIRECT_ARCHIVE else key,))]}
    if f.variant in MANAGER_FAILURES:
        sid = f.db.get_task(key).current_session_id
        cases['missing-end'] = [("DELETE FROM audit_log WHERE id=(SELECT max(id) FROM audit_log "
                                 "WHERE task_id=? AND action='session_end')", (key,))]
        cases['foreign-end'] = [("UPDATE audit_log SET agent='other' WHERE id=(SELECT max(id) FROM audit_log "
                                 "WHERE task_id=? AND action='session_end')", (key,))]
        cases['replacement'] = [("UPDATE tasks SET current_session_id='different' WHERE id=?", (key,))]
        if f.variant in NO_POST:
            cases['unreported-result'] = [('INSERT INTO task_results(task_id,agent,session_id,created_at) '
                                           'VALUES(?,?,?,?)', (key, MANAGER, sid, 'now'))]
            cases['unexpected-step'] = [("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                "VALUES(?,'orchestrator','orchestration_step',?,'now')", (key, json.dumps(dict(
                    step_number=1 if f.variant == 'manager-first-rc' else 2, decision=dict(action='done')))))]
        else:
            cases['wrong-sid'] = [("UPDATE task_results SET session_id='wrong' WHERE task_id=? AND session_id=?",
                                   (key, sid))]
            cases['wrong-body'] = [("UPDATE task_results SET output_summary='other' WHERE task_id=? AND session_id=?",
                                    (key, sid))]
            cases['prior-step-only'] = [("DELETE FROM audit_log WHERE task_id=? AND action='orchestration_step' "
                                         "AND json_extract(payload,'$.step_number')=2", (key,))]
            cases['changed-action'] = [("UPDATE audit_log SET payload=json_set(payload,'$.decision.action','done') "
                                        "WHERE task_id=? AND action='orchestration_step' "
                                        "AND json_extract(payload,'$.step_number')=2", (key,))]
        if f.variant == 'legacy-joint':
            cases['missing-passive-feedback'] = [('DELETE FROM audit_log WHERE id=?', (f.feedback,))]
            cases['wrong-passive-cause'] = [("UPDATE tasks SET note='other' WHERE id=?", (f.members[0],))]
        if f.variant in LEGACY_FAILURES:
            cases['structured-malformed'] = [("UPDATE task_results SET decision_json='{' WHERE task_id=? "
                                              "AND session_id=?", (key, sid))]
            cases['mixed-binding'] = [("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                "SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE task_id=? "
                "AND action='authority_policy_session_binding' AND json_extract(payload,'$.session_id')=?", (key, sid))]
            raw = json.dumps(f.legacy)
            values = {'duplicate-key': '{"action":"done",' + raw[1:]}
            if f.variant == 'legacy-explicit':
                values['fallback-same-decision'] = '[]'
            if f.variant == 'legacy-escalate':
                for i, (text, decision) in enumerate(f.fallbacks):
                    note = f"non-root escalation requested ({decision['reason']}); routed to parent"
                    cases[f'parser-fallback-{i}'] = [
                        ('UPDATE task_results SET output_summary=? WHERE task_id=? AND session_id=?', (text, key, sid)),
                        ("UPDATE audit_log SET payload=json_set(payload,'$.output_summary',?) "
                         "WHERE id=(SELECT max(id) FROM audit_log WHERE task_id=? AND action='completion_report')",
                         (text, key)),
                        ("UPDATE audit_log SET payload=json_set(payload,'$.decision',json(?)) WHERE task_id=? "
                         "AND action='orchestration_step' AND json_extract(payload,'$.step_number')=2",
                         (json.dumps(decision), key)),
                        ('UPDATE tasks SET note=? WHERE id=?', (note, key))]
            for name, value in values.items():
                cases[name] = [('UPDATE task_results SET output_summary=? WHERE task_id=? AND session_id=?',
                                (value, key, sid)),
                               ("UPDATE audit_log SET payload=json_set(payload,'$.output_summary',?) "
                                "WHERE id=(SELECT max(id) FROM audit_log WHERE task_id=? "
                                "AND action='completion_report')", (value, key))]
        if f.variant != 'manager-first-rc':
            cases['live-descendant'] = [("UPDATE tasks SET status='in_progress',completed_at=NULL WHERE id=?",
                                         (f.inner,))]
        return cases

    direct = f.variant in DIRECT_TERMINALS
    parent = f.parent if direct else f.sibling
    # The actual trigger still exists. A second terminal child with no
    # authenticated advance or earlier start cannot be assumed historical.
    cases['extra-successor'] = [("INSERT INTO tasks(id,status,assigned_agent,team,brief,created_at,updated_at,"
        "completed_at,parent_task_id) SELECT 'extra',status,assigned_agent,team,brief,created_at,updated_at,"
        "completed_at,parent_task_id FROM tasks WHERE id=?", (key,))]
    if not direct:
        cases['carrier-result'] = [('INSERT INTO task_results(task_id,agent,session_id,created_at) '
                                    "VALUES(?,'s3_alt','','now')", (parent,))]
        cases['carrier-session'] = [("UPDATE tasks SET current_session_id='other' WHERE id=?", (parent,))]
        cases['changed-cause'] = [("UPDATE tasks SET note='carrier chain aborted after '||? WHERE id=?", (key, parent))]
        cases['wrong-selection'] = [("UPDATE tasks SET reasoning_effort_override='low' WHERE id=?", (f.inner,))]
        if f.variant in ADMISSION_FAILURES:
            cases['false-success'] = [("UPDATE tasks SET status='completed',note='carrier chain complete' WHERE id=?",
                                       (parent,))]
            cases['wrong-trigger'] = [("UPDATE tasks SET note=replace(note,?,?) WHERE id=?", (key, f.children[0], parent))]
    if f.variant.endswith('-later'):
        cases['wrong-edge'] = [("UPDATE audit_log SET payload=json_set(payload,'$.spawned_child_id','stale') "
                                "WHERE task_id=? AND action='chain_auto_advance'", (parent,))]
    if f.variant in (*DIRECT_STOPS, *CARRIER_STOPS):
        control = "task_id=? AND action='task_cancelled'"
        cases['missing-control'] = [('DELETE FROM audit_log WHERE ' + control, (key,))]
        cases['early-control'] = [('UPDATE audit_log SET id=-1 WHERE ' + control, (key,))]
        cases['duplicate-control'] = [('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) '
            'SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE ' + control, (key,))]
        cases['changed-control'] = [("UPDATE audit_log SET agent='other' WHERE " + control, (key,))]
        if f.variant in RETIRED:
            debit = f.child_debits[0]
            for field, wrong in (('first_cause.stage', 'other'), ('logical_owner', 'other'), ('kind', 'started'),
                                 ('count', 2), ('disposition', 'unclosed_preparation'), ('attempt_id', 'bad')):
                cases['child-' + field] = [('UPDATE audit_log SET payload=json_set(payload,?,?) WHERE id=?',
                                            ('$.' + field, wrong, debit))]
            cases['late-debit'] = [('UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) WHERE id=?', (debit,))]
            cases['early-debit'] = [('UPDATE audit_log SET id=-1 WHERE id=?', (debit,))]
            cases['other-actor'] = [("UPDATE audit_log SET agent='other' WHERE id=?", (debit,))]
            cases['duplicate-debit'] = [('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) '
                'SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE id=?', (debit,))]
            if len(f.child_debits) == 2:
                cases['missing-first'] = [('DELETE FROM audit_log WHERE id=?', (debit,))]
                cases['reused-invocation'] = [("UPDATE audit_log SET payload=json_set(payload,'$.invocation_id',"
                    "(SELECT json_extract(payload,'$.invocation_id') FROM audit_log WHERE id=?)) WHERE id=?",
                    (debit, f.child_debits[1]))]
            cases['attachment-only'] = []
            cases['queue-only'] = []
            cases['opaque-attachment'] = []
            cases['conflicting-attachment'] = []
    else:
        cases['missing-trigger'] = [('DELETE FROM task_results WHERE task_id=?', (key,))]
        cases['wrong-verdict'] = [("UPDATE task_results SET verdict=? WHERE task_id=?",
                                   ('APPROVE' if f.variant == 'sole-mismatch' else 'REQUEST_CHANGES', key))]
    if f.variant in (*DIRECT_ARCHIVE, *CARRIER_ARCHIVE):
        cases['missing-feedback'] = [('DELETE FROM audit_log WHERE id=?', (f.feedback,))]
        cases['early-feedback'] = [('UPDATE audit_log SET id=-1 WHERE id=?', (f.feedback,))]
        cases['duplicate-feedback'] = [('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) '
                                       'SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE id=?',
                                       (f.feedback,))]
        cases['wrong-step'] = [("UPDATE audit_log SET payload=json_set(payload,'$.step_number',99) WHERE id=?",
                                 (f.feedback,))]
        wrong = f.reason.replace('label' if f.path + 'label' in f.errors_expected else 'retired', 'other')
        cases['wrong-field'] = [("UPDATE audit_log SET payload=json_set(payload,'$.decision.reason',?) WHERE id=?",
                                  (wrong, f.feedback)), ('UPDATE tasks SET note=? WHERE id=?', (wrong, parent))]
        if f.drift in DRIFT:
            original = list(f.errors_expected.items())
            label = f.path + 'label'
            invalid = {'wrong-slot': f.reason.replace('then[', 'then[1')}
            if len(original) > 1:
                invalid['reversed-fields'] = f'Invalid task attributes: {dict(reversed(original))}; no next leg created'
            if f.drift == 'numeric':
                wrong_order = {label: ['below_min', 'expected_integer']}
                invalid['reversed-errors'] = f'Invalid task attributes: {wrong_order}; no next leg created'
            if f.drift in ('mixed', 'before-archive', 'restored-first', 'after-clear', 'restore-after-clear',
                           'after-capture', 'frozen-use', 'before-proposal'):
                other = dict(original)
                if label in other:
                    del other[label]
                else:
                    other[label] = ['above_max_length']
                invalid['impossible-map'] = f'Invalid task attributes: {other}; no next leg created'
            if f.drift == 'before-validation':
                # A alone is possible even with this edit order. B alone is not.
                partial = {label: ['above_max_length']}
                invalid['missing-archive'] = f'Invalid task attributes: {partial}; no next leg created'
            for name, reason in invalid.items():
                cases[name] = [("UPDATE audit_log SET payload=json_set(payload,'$.decision.reason',?) WHERE id=?",
                                (reason, f.feedback)), ('UPDATE tasks SET note=? WHERE id=?', (reason, parent))]
                if direct:
                    cases[name].append(("UPDATE task_results SET output_summary=? WHERE task_id=? AND session_id=''",
                                         (reason, parent)))
            # Keep immutable rows intact. A promised next version must exist.
            if hasattr(f, 'edit_id'):
                cases['wrong-config-actor'] = [("UPDATE audit_log SET agent='other' WHERE id=?", (f.edit_id,))]
                cases['wrong-config-interval'] = [("UPDATE audit_log SET payload=json_set(payload,"
                    "'$.before.version',99) WHERE id=?", (f.edit_id,))]
            cases['missing-version'] = [('UPDATE task_attribute_definitions SET current_version=current_version+1 '
                                         'WHERE definition_id=?', (f.definition['definition_id'],))]
        if direct:
            where = " WHERE task_id=? AND session_id=''"
            cases['wrong-field'].append(('UPDATE task_results SET output_summary=?' + where, (wrong, parent)))
            cases['wrong-confidence'] = [('UPDATE task_results SET confidence_score=80' + where, (parent,))]
            cases['missing-result'] = [('DELETE FROM task_results' + where, (parent,))]
            cases['wrong-result-owner'] = [("UPDATE task_results SET agent='other'" + where, (parent,))]
            cases['result-before-trigger'] = [('UPDATE task_results SET id=-1' + where, (parent,))]
            cases['duplicate-result'] = [('INSERT INTO task_results(task_id,agent,session_id,status,confidence_score,'
                'output_summary,risks_flagged,created_at) SELECT task_id,agent,session_id,status,confidence_score,'
                'output_summary,risks_flagged,created_at FROM task_results' + where, (parent,))]
            cases['wrong-brief'] = [("UPDATE tasks SET brief='other' WHERE id=?", (f.children[0],))]
            cases['wrong-first-selection'] = [("UPDATE tasks SET model_override='other' WHERE id=?", (f.children[0],))]
            if f.variant == 'direct-archive-history':
                cases['unresolved-twin'] = [("DELETE FROM audit_log WHERE task_id=? AND action='session_start'",
                                             (f.older,))]
    if f.variant in ('prior-stop', 'prior-refused', 'sole-prior-stop'):
        cases['unresolved-twin'] = [("DELETE FROM audit_log WHERE task_id=? AND action='task_cancelled'", (f.older,))]
        cases['late-old-control'] = [("UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) "
                                      "WHERE task_id=? AND action='task_cancelled'", (f.older,))]
        cases['wrong-old-control'] = [("UPDATE audit_log SET agent='other' WHERE task_id=? "
                                       "AND action='task_cancelled'", (f.older,))]
    if f.variant in ('prior-carrier-later', 'sole-prior-carrier'):
        cases['unjoined'] = [('DELETE FROM audit_log WHERE id=?', (f.old_join,))]
        cases['displaced-spawn'] = [("UPDATE audit_log SET payload=json_set(payload,'$.children_ids[0]',?) "
                                     "WHERE task_id=? AND action='fanout_spawned'", (f.older, f.parent))]
        cases['old-verdict'] = [("UPDATE task_results SET verdict='REQUEST_CHANGES' WHERE task_id=?", (f.last_inner,))]
    if f.variant in ('prior-refused', 'prior-retry', 'retry-stop'):
        cases['old-charge'] = [("UPDATE audit_log SET payload=json_set(payload,'$.count',0) WHERE id=?",
                                (f.child_debits[0],))]
    if f.prior:
        cases.update({'prior-' + label: [change] for label, change in _prior_damage(f).items()})
        if f.prior in PRIOR_DISPLAY:
            cases['prior-displaced-binding'].append(("UPDATE audit_log SET payload=json_set(payload,'$.session_id','other') "
                "WHERE task_id=? AND action='session_start' AND json_extract(payload,'$.session_id')=?",
                (f.sibling, f.db.get_task(f.sibling).current_session_id)))
        if f.prior in PRIOR_FEEDBACK:
            cases['prior-impossible-reason'] = [
                ("UPDATE task_results SET output_summary='no such rejection' WHERE id=?", (f.pair_rows[1][0],)),
                ("UPDATE audit_log SET payload=json_set(payload,'$.decision.reason','no such rejection') WHERE id=?",
                 (f.pair_events[4][0],))]
            if f.prior in ('aliases', 'aliases-between'):
                errors = {'attributes.prior': ['unknown_key'], 'attributes.current': ['unknown_key']}
                for label in (('both', 'current') if f.prior == 'aliases' else ('both',)):
                    wrong = 'Invalid task attributes: ' + str(errors if label == 'both' else {
                        'attributes.current': ['unknown_key']})
                    cases['prior-invalid-' + label] = [
                        ('UPDATE task_results SET output_summary=? WHERE id=?', (wrong, f.pair_rows[1][0])),
                        ("UPDATE audit_log SET payload=json_set(payload,'$.decision.reason',?) WHERE id=?",
                         (wrong, f.pair_events[4][0]))]
        if hasattr(f, 'old_work'):
            cases['prior-retained'] = []
    return cases


def _challenge_join(stack: ExitStack, f: Any) -> None:
    """Damage one stored input per savepoint. Require a fresh proof, not a changed owner key."""
    from runtime.orchestrator import ordinary_return, task_pause

    original = task_pause.eligible
    prove = ordinary_return._Dispatch.prove
    loop = asyncio.get_running_loop()
    f.challenges = []

    def challenge(owner: Any, gate: str, manager: Any, check: Any = None) -> None:
        assert manager and f.db._lock._is_owned()
        child = f.children[0]
        cases = {}
        if f.variant in TERMINAL_CASES:
            if f.variant in SOLE and gate != 'selection':
                _join_comparisons(f, owner, gate, check or (lambda: original(
                    owner.orch, owner.task, manager=manager, invocation=owner)))
            cases = _terminal_damage(f)
        elif f.variant == 'combined':
            for key, _, kind, _ in f.allocation:
                cases[kind + '-early-' + str(key)] = [('UPDATE audit_log SET id=-1 WHERE id=?', (key,))]
                cases[kind + '-late-' + str(key)] = [
                    ('UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) WHERE id=?', (key,))]
            for action in ('session_start', 'task_native_launch_boundary'):
                cases[action] = [('UPDATE audit_log SET id=-1 WHERE id=(SELECT min(id) FROM audit_log '
                                  'WHERE task_id=? AND action=?)', (child, action))]
            cases['ordinal'] = [('UPDATE task_attachments SET ordinal=3 WHERE task_id=? AND ordinal=0', (child,))]
            cases['uploader'] = [("UPDATE task_attachments SET uploaded_by='other' WHERE task_id=? AND ordinal=1",
                                  (child,))]
            cases['missing'] = [("DELETE FROM audit_log WHERE id=?", (f.allocation[-1][0],))]
            cases['duplicate'] = [('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) '
                                   'SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE id=?',
                                   (f.allocation[-1][0],))]
        elif f.variant in STOPPED_MEMBERS:
            action = 'task_cancelled' if f.variant == 'cancelled' else 'escalation_superseded'
            args = (f.sibling, action)
            cases['missing-control'] = [('DELETE FROM audit_log WHERE task_id=? AND action=?', args)]
            cases['early-control'] = [('UPDATE audit_log SET id=-1 WHERE task_id=? AND action=?', args)]
            cases['changed-note'] = [("UPDATE tasks SET note='different' WHERE id=?", (f.sibling,))]
            if f.variant == 'cancelled':
                cases['missing-stamp'] = [('UPDATE tasks SET cancelled_at=NULL WHERE id=?', (f.sibling,))]
            else:
                cases['wrong-successor'] = [("UPDATE audit_log SET payload=json_set(payload,"
                    "'$.successor_root','absent') WHERE task_id=? AND action=?", args)]
                cases['live-child'] = [("UPDATE tasks SET status='in_progress',completed_at=NULL WHERE id=?", (f.inner,))]
        elif f.variant in INNER_MEMBERS:
            member = f.sibling
            target = member if f.variant == 'manager-child' else getattr(f, 'tail_inner', getattr(f, 'last_inner', f.inner))
            sid = f.db.get_task(target).current_session_id
            assert sid
            cases['missing-exact'] = [('DELETE FROM task_results WHERE task_id=? AND session_id=?', (target, sid))]
            cases['wrong-actor'] = [("UPDATE task_results SET agent='other' WHERE task_id=? AND session_id=?",
                                     (target, sid))]
            if f.variant == 'manager-child':
                cases['wrong-final'] = [("UPDATE audit_log SET payload='{}' WHERE task_id=? "
                    "AND action='orchestration_step' AND json_extract(payload,'$.step_number')=2", (member,))]
                cases['live-child'] = [("UPDATE tasks SET status='in_progress',completed_at=NULL WHERE id=?", (f.inner,))]
            else:
                cases['carrier-sid'] = [('UPDATE tasks SET current_session_id=? WHERE id=?', (sid, member))]
                cases['wrong-parent'] = [("UPDATE tasks SET parent_task_id=? WHERE id=?", (child, f.inner))]
                cases['first-selection'] = [("UPDATE tasks SET reasoning_effort_override='low' WHERE id=?", (f.inner,))]
                if target != f.inner:
                    cases['wrong-origin'] = [("UPDATE audit_log SET payload=json_set(payload,"
                        "'$.chain_origin_step_audit_id',-1) WHERE id=(SELECT min(id) FROM audit_log "
                        "WHERE task_id=? AND action='chain_auto_advance')", (member,))]
                if f.variant in CARRIER_RANGES:
                    cases['terminal-miss'] = []
                    if f.variant == 'pipeline-sparse':
                        for edge in ('min', 'max'):
                            for kind, payload in (('malformed', '{'), ('duplicate', '{"leg_index":1,"leg_index":2}'),
                                                  ('storage', b'{}'), ('oversize', 'x' * 16777217)):
                                cases[kind + '-' + edge] = [(f"UPDATE audit_log SET payload=? WHERE id=(SELECT "
                                    f"{edge}(id) FROM audit_log WHERE task_id=? AND action='chain_auto_advance')",
                                    (payload, member))]
        elif f.variant in ('inherit', 'retry-blocked'):
            linked = f.sibling if f.variant == 'inherit' else child
            cases['path'] = [("UPDATE audit_log SET payload='{}' WHERE task_id='prior-1' "
                              "AND action='escalation_superseded'", ())]
            cases['status'] = [("UPDATE tasks SET status='completed' WHERE id=?", (f.remote,))]
            cases['agent'] = [("UPDATE tasks SET assigned_agent='s3_review' WHERE id=?", (f.remote,))]
            if f.variant == 'inherit':
                path = '$.decision.' + ('children[0].' if f.scenario == 'recovered-last' else '') + 'model'
                cases['key-present'] = [("UPDATE audit_log SET payload=json_set(payload,?,NULL) "
                    "WHERE task_id=? AND action='orchestration_step' AND json_extract(payload,'$.step_number')=3",
                    (path, f.parent))]
                cases['edge'] = [("UPDATE tasks SET revisit_of_task_id=NULL WHERE id=?", (linked,))]
                cases['source'] = [("UPDATE tasks SET override_source='manager' WHERE id=?", (linked,))]
                cases['paired'] = [("UPDATE tasks SET model_override='gpt-5-wrong' WHERE id=?", (linked,)),
                    ("UPDATE audit_log SET payload=json_set(payload,'$.model_override','gpt-5-wrong') "
                     "WHERE task_id=? AND action='task_created'", (linked,))]
        else:
            assert f.variant in ('absent-binding', 'sparse-binding')
            scope = "task_id=? AND agent=? AND action='authority_policy_session_binding'"
            cases['mixed'] = [("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                "VALUES(?,?,'authority_policy_session_binding',?,'now')",
                (f.parent, MANAGER, json.dumps(dict(session_id=f.previous, mode='legacy_static'))))]
            if f.variant == 'sparse-binding':
                for bound in ('min', 'max'):
                    cases['malformed-' + bound] = [(f"UPDATE audit_log SET payload='{{' WHERE id="
                                                    f"(SELECT {bound}(id) FROM audit_log WHERE {scope})", (f.parent, MANAGER))]
                cases['oversize'] = [(f'UPDATE audit_log SET payload=zeroblob(16777217) WHERE id='
                                      f'(SELECT max(id) FROM audit_log WHERE {scope})', (f.parent, MANAGER))]
            cases['terminal-miss'] = []
        rejected = []

        def observed(*args: Any, **kwargs: Any) -> Any:
            try:
                return prove(*args, **kwargs)
            except (ValueError, TypeError, KeyError, sqlite3.Error) as exc:
                rejected.append(getattr(exc, 'code', type(exc).__name__))
                raise

        captured = owner.join_owner
        for name, statements in cases.items():
            f.conn.execute('SAVEPOINT damaged_input').close()
            try:
                for sql, args in statements:
                    with closing(f.conn.execute(sql, args)) as cur:
                        assert cur.rowcount == 1, name
                before = f.conn.total_changes, len(f.commits), len(f.claims), len(f.puts)
                n = len(rejected)
                with ExitStack() as damage:
                    damage.enter_context(patch.object(ordinary_return._Dispatch, 'prove', observed))
                    damage.enter_context(patch.object(f, 'damaged', name, create=True))
                    if name == 'opaque-attachment':
                        damage.enter_context(patch.object(f.org, '_native_task_users',
                                                          {*f.org._native_task_users, object()}))
                    if name == 'conflicting-attachment':
                        from dataclasses import replace
                        rival = replace(f.retired_child, attachment=SimpleNamespace(slug=f.org.slug))
                        damage.enter_context(patch.object(f.queue, '_native_work', {*f.queue._native_work, rival}))
                    if name == 'prior-retained':
                        assert f.old_work.item[1] == f.debtor and f.old_work.invocation is None
                        damage.enter_context(patch.object(f.queue, '_native_work', {*f.queue._native_work, f.old_work}))
                        damage.enter_context(patch.object(f.org, '_native_task_users',
                                                          {*f.org._native_task_users, f.old_work}))
                    if name in ('attachment-only', 'queue-only'):
                        # Same receipt without positive release, even with no invocation pointer.
                        obj, field = ((f.org, '_native_task_users') if name == 'attachment-only'
                                      else (f.queue, '_native_work'))
                        assert f.retired_child.invocation is None
                        damage.enter_context(patch.object(obj, field, {*getattr(obj, field), f.retired_child}))
                    if name == 'terminal-miss':
                        outer = _ReadBudget()
                        damage.enter_context(_sql_budget(f.conn, outer))
                    if check is None:
                        assert not original(owner.orch, owner.task, manager=manager, invocation=owner), (gate, name)
                    else:
                        assert not check(), (gate, name)
                    if name == 'terminal-miss':
                        exhausted, = f.exhausted_meters
                        f.exhausted_meters.clear()
                        # _bounded_rows converts SQLITE_INTERRUPT to its
                        # category-only refusal after closing the cursor.
                        assert rejected[-1] == 'CodingAuthorityHistoryError', rejected
                        assert exhausted._sql_exhaustion.dimension == 'sql'
                        initial = outer.sql_steps
                        with closing(f.conn.execute('SELECT count(*) FROM audit_log WHERE length(task_id)>0')) as c:
                            assert c.fetchone()[0] > 2048
                        assert outer.sql_steps > initial and exhausted.sql_steps == 2001000
                        print('CARRIER exhausted terminal probe' if f.variant in CARRIER_RANGES else 'LEGACY exhausted terminal probe', f.mode, gate, exhausted.sql_steps, flush=True)
                assert len(rejected) == n + 1 and owner.join_owner is captured, (gate, name, rejected)
                if name == 'prior-displaced-feedback':
                    assert rejected[-1] == 'ordinary_feedback_pair', (gate, rejected[-1])
                    print('HISTORY displaced pairing refused', f.mode, gate, f.hole, flush=True)
                if name == 'prior-unassigned-settled':
                    assert rejected[-1] == 'ordinary_feedback_allocation', (gate, rejected[-1])
                    print('HISTORY unassigned settled after carrier and terminal', f.mode, gate, flush=True)
                if name in ('prior-invalid-current', 'prior-invalid-both'):
                    assert rejected[-1] == 'ordinary_feedback_reason', (gate, name, rejected[-1])
                assert before == (f.conn.total_changes, len(f.commits), len(f.claims), len(f.puts))
            finally:
                f.conn.execute('ROLLBACK TO damaged_input').close()
                f.conn.execute('RELEASE damaged_input').close()
        f.challenges.append(gate)
        print('JOIN damaged inputs', f.mode, gate, dict(zip(cases, rejected, strict=True)), flush=True)

    def deciding(orch: Any, task: Any, **kwargs: Any) -> bool:
        owner = kwargs.get('invocation')
        expected = 5 if f.prior in PRIOR_REPEAT else 4 if f.prior or f.variant in HISTORY else 3
        if (owner and task.id == getattr(f, 'parent', None) and task.orchestration_step_count == expected
                and not hasattr(f, 'challenge_refusal')):
            try:
                if owner.commit_entered:
                    challenge(owner, 'claim', kwargs['manager'])
                elif owner.join_owner and f.loss == 'none' and f.variant in ('inherit', 'retry-blocked', *CARRIER_RANGES, *TERMINAL_CASES):
                    challenge(owner, 'prepare', kwargs['manager'])
                elif not owner.join_owner:
                    with owner._manager_view() as manager, f.db._lock:
                        if f.variant in TERMINAL_CASES:
                            # The savepoint restores the database. Restore any
                            # erroneous in-memory capture as well, so that the
                            # real take observes only the intact evidence.
                            with patch.object(owner, 'join_owner', None), \
                                    patch.object(owner, 'join_pending', owner.join_pending):
                                try:
                                    challenge(owner, 'selection', manager)
                                except AssertionError as exc:
                                    # Raise at _advance after the native worker
                                    # retires, even if the intact read succeeds.
                                    f.errors.append(exc)
                        else:
                            challenge(owner, 'selection', manager)
            except Exception as exc:
                f.errors.append(exc)
                raise
        admitted = original(orch, task, **kwargs)
        if (owner and task.id == getattr(f, 'parent', None) and task.orchestration_step_count == expected
                and owner.join_owner and admitted and getattr(f, 'drift', None) == 'after-capture'
                and not hasattr(f, 'restored_label')):
            assert not f.db._lock._is_owned() and not f.db.in_transaction
            _validation_edit(f, loop, 'after-capture')
            assert f.restored_label['version'] == 3
            print('VALIDATION restored after selection', f.mode, flush=True)
        if (owner and task.id == getattr(f, 'parent', None) and task.orchestration_step_count == expected
                and f.variant in SOLE and admitted):
            print('SOLE before price' if not owner.commit_entered else 'SOLE before claim', f.mode,
                  'join', bool(owner.join_owner), flush=True)
            if not owner.join_owner:
                f.errors.append(AssertionError('single member admitted without Join'))
            else:
                roster, identity, payments = owner.join_owner
                assert roster and not payments and owner.event_owner is None and not owner.metadata
                member, = identity[14]
                assert member[0] == f.trigger
                if f.variant in SOLE_STOPS:
                    assert member[1:4] == (None, None, f.stop_id)
        return admitted

    def selected(proof: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            owner = kwargs.get('invocation')
            if (f.variant in ('direct-frozen-use', 'direct-after-clear', 'carrier-after-validation-later')
                    and owner and hasattr(f, 'original') and proof.source == f.parent):
                return _feedback_ranges(f, proof, prove, *args, **kwargs)
            return prove(proof, *args, **kwargs)
        except (ValueError, TypeError, KeyError) as exc:
            print('JOIN selection refused', f.mode, getattr(exc, 'code', type(exc).__name__), flush=True)
            raise

    stack.enter_context(patch.object(ordinary_return._Dispatch, 'prove', selected))
    if f.variant in SOLE:
        omission = ordinary_return.check_omission

        def classify(db: Any, task: dict, budget: Any, **kwargs: Any) -> Any:
            result = omission(db, task, budget, **kwargs)
            if (result is None and kwargs.get('invocation') and kwargs.get('dependencies')
                    and task['id'] == f.parent and task['orchestration_step_count'] == 3 and hasattr(f, 'original')
                    and not hasattr(f, 'damaged')):
                # Probe the second gate only if classification masked it.
                from runtime.orchestrator.orchestrator import completion_report_from_result_row
                proof = ordinary_return._Dispatch(db, kwargs['conn'], task, budget)
                proof.join = kwargs['dependencies']
                source, = proof.rows('tasks', 'id=?', (f.parent,), ('note', 'session_timeout_seconds'))
                proof.task = {**task, **source}
                row, = proof.rows('task_results', 'task_id=? AND session_id=?', (f.parent, f.previous))
                report = completion_report_from_result_row(f.parent, row)
                step, = [e for e in proof.audits(f.parent) if e['action'] == 'orchestration_step'
                         and e['payload']['step_number'] == f.step]
                try:
                    proof.join_members(report.decision, step['id'], [], None, row['id'])
                except ValueError as exc:
                    print('SOLE masked membership refusal', f.mode, getattr(exc, 'code', type(exc).__name__), flush=True)
                else:
                    print('SOLE membership accepted without classification', f.mode, flush=True)
            return result

        stack.enter_context(patch.object(ordinary_return, 'check_omission', classify))
    if f.loss == 'join-capacity' or f.variant in TERMINAL_CASES and f.loss != 'none':
        f.challenge_refusal = challenge
    # Instrumentation precedes _configure, which sets drift from the variant.
    if not hasattr(f, 'challenge_refusal') or f.variant.endswith(('-after-capture', '-after-capture-later')):
        stack.enter_context(patch.object(task_pause, 'eligible', deciding))


def _feedback_ranges(f: Any, proof: Any, prove: Any, *args: Any, **kwargs: Any) -> Any:
    """Check the actual indexed pages, including misses on both sides of the clear."""
    from runtime.workflows.sequential_history import _sql_budgets

    ranges = [
        ('task_attribute_key_owners', "key='label'", 'sqlite_autoindex_task_attribute_key_owners_1'),
        ('task_attribute_definition_versions', f"definition_id='{f.definition['definition_id']}'",
         'sqlite_autoindex_task_attribute_definition_versions_1'),
        ('audit_log', "task_id='config:task_attributes' AND action='org_config_write'", 'idx_audit_log_task_id'),
    ]
    if f.variant in DIRECT_ARCHIVE:
        ranges.append(('tasks', f"parent_task_id='{f.parent}'", 'idx_tasks_parent'))
    pages = {table: [] for table, _, _ in ranges}

    def trace(sql: str) -> None:
        for table, predicate, _ in ranges:
            if f'FROM "{table}"' in sql and f'WHERE ({predicate}) AND rowid>=' in sql:
                conn, meter = _sql_budgets.get()[-1]
                assert conn is proof.conn and meter is proof.budget and conn.in_transaction and f.db._lock._is_owned()
                pages[table].append((sql, meter.traversed, meter.accepted_rows))

    with f.db.observe_trace(trace) as observed:
        result = prove(proof, *args, **kwargs)
    assert not observed.failed
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        for table, predicate, index in ranges:
            ids = [i for i, in peer.execute(f'SELECT rowid FROM {table} WHERE {predicate} ORDER BY rowid')]
            probes = pages[table]
            assert ids and len(probes) == len(ids) + 1, (table, len(ids), len(probes))
            for n, (sql, work, count) in enumerate(probes):
                start = ids[n - 1] + 1 if n else -(1 << 63)
                assert f'rowid>={start} ORDER BY rowid' in sql
                assert any('SEARCH' in detail and index in detail for *_, detail in peer.execute(
                    'EXPLAIN QUERY PLAN ' + sql))
                if n:
                    assert work > probes[n - 1][1] and count == probes[n - 1][2] + 1
    owner = kwargs['invocation']
    gate = ('refusal' if proof.refusal_check else 'claim' if owner.commit_entered else
            'prepare' if owner.join_owner else 'selection')
    print('VALIDATION indexed through miss', f.mode, gate, {k: len(v) for k, v in pages.items()}, flush=True)
    return result


def _carrier_noise(f: Any) -> None:
    # Interleave foreign matches before, between and after actual advance commits.
    rows = [(key, 'peer', 'chain_auto_advance', '{}') for key in ('A', 'Z') for _ in range(1024)]
    rows.extend([(f.sibling, 'peer', 'noise', '{}')] * 12)
    with closing(sqlite3.connect(f.db_path, timeout=0)) as peer, peer:
        with closing(peer.executemany("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                                      "VALUES(?,?,?,?,'now')", rows)) as cursor:
            assert cursor.rowcount == len(rows)


def _observe_bindings(stack: ExitStack, f: Any) -> None:
    from runtime.workflows import sequential_run_validation
    from runtime.workflows.sequential_history import _sql_budgets
    from runtime.orchestrator import task_pause

    carrier = f.variant in CARRIER_RANGES
    action = 'chain_auto_advance' if carrier else 'authority_policy_session_binding'
    key = f.sibling if carrier else f.parent
    if carrier:
        _carrier_noise(f)
    foreign = [] if carrier else [(other, MANAGER, action, '{}') for other in ('A', 'Z') for _ in range(1024)]
    rows = list(foreign)
    if f.variant == 'sparse-binding':
        for i in range(2):
            rows.extend([(f.parent, 'other', action, '{}')] * 12)
            rows.append((f.parent, MANAGER, action, json.dumps(dict(session_id=f'old-{i}', mode='legacy_static'))))
            rows.extend(foreign)
    rows.extend([(key, MANAGER, 'noise', '{}')] * 1024)
    with closing(sqlite3.connect(f.db_path, timeout=0)) as peer, peer:
        with closing(peer.executemany("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                                      "VALUES(?,?,?,?,'now')", rows)) as cursor:
            assert cursor.rowcount == len(rows)
        f.binding_rows = peer.execute('SELECT id,agent,action,payload FROM audit_log WHERE task_id=? ORDER BY id',
                                      (key,)).fetchall()
    f.binding_reads, f.exhausted_meters = [], []
    original, admission = sequential_run_validation._bounded_rows, task_pause.eligible
    current = threading.local()

    def deciding(orch: Any, task: Any, **kwargs: Any) -> bool:
        owner = kwargs.get('invocation')
        if not owner or task.id != f.parent:
            return admission(orch, task, **kwargs)
        current.gate = 'claim' if owner.commit_entered else 'prepare' if owner.join_owner else 'selection'
        try:
            return admission(orch, task, **kwargs)
        finally:
            del current.gate

    def capture(conn: sqlite3.Connection, table: str, columns: tuple, allowed: tuple, budget: Any,
                **kwargs: Any) -> Any:
        gate = getattr(current, 'gate', None)
        damage = getattr(f, 'damaged', None)
        relevant = (kwargs.get('where') == "task_id=? AND action='chain_auto_advance'" and kwargs['args'] == (key,)
                    if carrier else action in kwargs.get('where', ''))
        withheld = carrier and damage and damage.startswith(('storage-', 'oversize-'))
        if not gate or not relevant or damage and damage != 'terminal-miss' and not withheld:
            yield from original(conn, table, columns, allowed, budget, **kwargs)
            return
        fields = ('id', 'agent', 'action', 'payload') if carrier else ('payload',)
        assert conn is f.conn and columns == fields
        pages, payloads, closed = [], [], []
        initial_work = budget.traversed

        class Observed(sqlite3.Cursor):
            def execute(self, sql: str, parameters: tuple = ()) -> Any:
                owner, meter = _sql_budgets.get()[-1]
                assert owner is conn and meter is budget and conn.in_transaction and f.db._lock._is_owned()
                pages.append((sql, parameters, budget.traversed, budget.accepted_rows, budget.consumed))
                if damage == 'terminal-miss' and len(payloads) == (2 if f.variant in ('sparse-binding', 'pipeline-sparse') else 0):
                    # Spend the actual remaining VM credit, leaving the
                    # last few thousand instructions for the same-task tail.
                    assert meter.sql_limit == 2000000 and meter.sql_steps < 1997000
                    with closing(conn.cursor()) as spend:
                        for _ in range(1200):
                            if meter.sql_steps >= 1997000:
                                break
                            spend.execute('WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n '
                                          'WHERE x<100) SELECT sum(x) FROM n').fetchone()
                    assert 1997000 <= meter.sql_steps < meter.sql_limit
                    try:
                        super().execute(sql, parameters)
                    except sqlite3.OperationalError as exc:
                        assert exc.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT
                        f.exhausted_meters.append(meter)
                        raise
                    raise AssertionError('terminal probe escaped the shared meter')
                return super().execute(sql, parameters)

            def close(self) -> None:
                super().close()
                closed.append(True)

        # Use a native cursor on the actual connection. No factory change for
        # the shared connection or any other reader, including nested reads.
        view = SimpleNamespace(cursor=lambda: conn.cursor(factory=Observed))
        try:
            for row in original(view, table, columns, allowed, budget, **kwargs):
                payloads.append(tuple(row[:len(fields)]))
                yield row
        finally:
            assert closed == [True]
            if withheld:
                # Charge even a refused candidate. None of its gated cells
                # should have crossed into the returned payload stream.
                assert len(payloads) == int(damage.endswith('-max')) and len(pages) == len(payloads) + 1
                assert budget.accepted_rows == pages[-1][3] + 1 and budget.consumed == pages[-1][4]
                print('CARRIER withheld', f.mode, gate, damage, 'charged', budget.accepted_rows, flush=True)
        assert len(pages) == len(payloads) + 1
        assert pages[0][2] > initial_work and budget.accepted_rows == pages[-1][3]
        f.binding_reads.append((gate, pages, payloads))

    stack.enter_context(patch.object(task_pause, 'eligible', deciding))
    stack.enter_context(patch.object(sequential_run_validation, '_bounded_rows', capture))


def _check_bindings(f: Any) -> None:
    assert {gate for gate, _, _ in f.binding_reads} >= {'selection', 'claim'}, f.mode
    with closing(_reader(f)) as peer:
        roots = dict(peer.execute('SELECT rootpage,name FROM sqlite_schema WHERE rootpage>0'))
        ordered = f.binding_rows
        carrier = f.variant in CARRIER_RANGES
        if carrier:
            assert {gate for gate, _, _ in f.binding_reads} == {'selection', 'prepare', 'claim'}
            matches = [(r[0], r) for r in ordered if r[2] == 'chain_auto_advance']
            chain = [f.inner] if f.variant == 'expect-only' else [f.inner, f.last_inner, f.tail_inner]
            for index, (_, (_, actor, _, raw)) in enumerate(matches, 1):
                edge = json.loads(raw)
                assert actor == 'orchestrator' and edge['leg_index'] == index
                assert edge['triggering_child_id'] == chain[index - 1] and edge['spawned_child_id'] == chain[index]
                assert edge['triggering_verdict'] == 'APPROVE'
        else:
            matches = [(i, (p,)) for i, a, k, p in ordered if a == MANAGER and k == 'authority_policy_session_binding']
        assert len(matches) == (2 if f.variant in ('sparse-binding', 'pipeline-sparse') else 0)
        for gate, pages, returned in f.binding_reads:
            assert returned == [p for _, p in matches]
            after = -(1 << 63)
            for n, (sql, args, work, count, size) in enumerate(pages):
                prefix = (f.sibling,) if carrier else (f.parent, MANAGER)
                assert args[:-3] == prefix and args[-3] == after and all(type(v) is int for v in args[-3:])
                assert args[-2] == 8192 - count and args[-1] == 64 * 1048576 - size and work > 0
                end = matches[n][0] if n < len(matches) else (1 << 63)
                examined = sum(after <= i <= end for i, *_ in ordered)
                plan = [r[3] for r in peer.execute('EXPLAIN QUERY PLAN ' + sql, args)]
                program = peer.execute('EXPLAIN ' + sql, args).fetchall()
                opened = {r[2]: roots[r[3]] for r in program if r[1] == 'OpenRead'}
                if carrier and 'idx_audit_log_action' in opened.values():
                    # On the rejected reader the task range is only the
                    # reference. Count foreign action keys up to the hit too.
                    visits, = peer.execute("SELECT count(*) FROM audit_log WHERE action='chain_auto_advance' "
                        "AND id BETWEEN ? AND ?", (after, min(end, (1 << 63) - 1))).fetchone()
                    print('CARRIER action range', f.mode, gate, after, 'keys', visits, 'task reference', examined,
                          'returned', int(n < len(matches)), plan, flush=True)
                assert set(opened.values()) == {'audit_log', 'idx_audit_log_task_id'}, opened
                print('CARRIER range' if carrier else 'LEGACY range', f.mode, gate, after, 'examined', examined, 'returned',
                      int(n < len(matches)), 'boundary', int(n == len(matches)), plan, flush=True)
                assert any('SEARCH' in s and 'idx_audit_log_task_id' in s and 'task_id=?' in s for s in plan)
                assert not any(r[1] in ('SorterOpen', 'OpenAutoindex', 'OffsetLimit') for r in program)
                index, = [c for c, name in opened.items() if name == 'idx_audit_log_task_id']
                variables = {r[2]: r[3] for r in program if r[1] == 'Variable'}
                seek, = [r for r in program if r[1] == 'SeekGE' and r[2] == index]
                stop, = [r for r in program if r[1] == 'IdxGT' and r[2] == index]
                advance, = [r for r in program if r[1] == 'Next' and r[2] == index]
                assert seek[4] == stop[4] == variables[1] and variables[len(prefix)+1] == variables[1] + 1
                assert (seek[5], stop[5]) == ('2', '1')
                assert seek[0] < stop[0] == advance[3] < advance[0] < stop[3] == seek[3]
                filters = [r for r in program if r[1] == 'Ne' and r[3] == advance[0]]
                limit, = [r for r in program if r[1] == 'DecrJumpZero']
                assert len(filters) == (1 if carrier else 2)
                assert stop[0] < filters[0][0] <= filters[-1][0] < limit[0] < advance[0]
                if n < len(matches):
                    raw_bytes = sum(len(v.encode()) for v in returned[n] if isinstance(v, str))
                    assert pages[n + 1][3] == count + 1 and pages[n + 1][4] >= size + raw_bytes
                    assert pages[n + 1][2] > work
                    after = end + 1


def _observe_refusal_range(stack: ExitStack, f: Any, key: str, reads: list) -> None:
    """Capture completed production reads, including the independent post-COMMIT readback."""
    from dataclasses import replace
    from runtime.orchestrator import launch_refusals

    action = 'task_native_launch_boundary'
    with closing(sqlite3.connect(f.db_path, timeout=0)) as peer, peer:
        assert 'A' < key < 'Z'
        # The first worker allowance seeks a genuinely absent task key.
        # Later reads must step over newer actions on that task.
        noise = [(key, 'noise')] * 5 if reads or key == f.parent else []
        with closing(peer.executemany(
                "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES(?,'foreign',?,'{}','now')",
                [(other, action) for other in ('A', 'Z') for _ in range(512)] + noise)) as cursor:
            assert cursor.rowcount == 1024 + len(noise)
    execute = f.db.execute
    fail = launch_refusals.fail_refusal
    failing = False

    def failure(*args: Any, **kwargs: Any) -> bool:
        nonlocal failing
        failing = True
        try:
            return fail(*args, **kwargs)
        finally:
            failing = False

    def capture(sql: str, parameters: Any = ()) -> Any:
        result = execute(sql, parameters)
        if not isinstance(parameters, (tuple, list)) or tuple(parameters[-2:]) != (key, action):
            return result
        assert f.db._lock._is_owned()
        gate = ('readback' if len(parameters) == 2 else 'failure' if failing
                else 'allowance' if f.conn.in_transaction else 'debit')
        rows = result.fetchall()
        with closing(_reader(f)) as peer:
            ordered = peer.execute('SELECT id,action,payload,agent FROM audit_log WHERE task_id=? ORDER BY id DESC',
                                   (key,)).fetchall()
        reads.append((gate, sql, tuple(parameters), f.conn.in_transaction, list(map(tuple, rows)), ordered))
        return replace(result, _rows=iter(rows))

    stack.enter_context(patch.object(f.db, 'execute', capture))
    stack.enter_context(patch.object(launch_refusals, 'fail_refusal', failure))


def _check_refusal_range(f: Any, key: str, reads: list) -> None:
    """Prove the task range independently of LIMIT, which counts matches only."""
    action = 'task_native_launch_boundary'
    assert {r[0] for r in reads} == {'allowance', 'debit', 'readback', 'failure'}
    assert [sum(r[1] == action for r in rows) for gate, *_, rows in reads if gate == 'allowance'] == (
        [0, 1, 2] if key != f.parent else [3, 4, 5])
    with closing(_reader(f)) as peer:
        roots = dict(peer.execute('SELECT rootpage,name FROM sqlite_schema WHERE rootpage>0'))
        action_column, = [r[0] for r in peer.execute('PRAGMA table_info(audit_log)') if r[1] == 'action']
        if key != f.parent:
            assert reads[0][0] == 'allowance' and reads[0][-1] == []
        for gate, sql, args, writing, returned, ordered in reads:
            assert writing == (gate == 'allowance')
            limit = 1 if gate == 'readback' else 3
            matches = [(i, row) for i, row in enumerate(ordered, 1) if row[1] == action][:limit]
            expected = [(row[2],) if limit == 1 else (row[2], row[3] == args[0]) for _, row in matches]
            assert returned == expected
            plan = [r[3] for r in peer.execute('EXPLAIN QUERY PLAN ' + sql, args)]
            program = peer.execute('EXPLAIN ' + sql, args).fetchall()
            opened = {r[2]: roots[r[3]] for r in program if r[1] == 'OpenRead'}
            print('RANGE', key, gate, 'matches', [r[1][0] for r in matches], 'returned', len(returned),
                  'task prefix', matches[-1][0] if len(matches) == limit else len(ordered), plan, flush=True)
            assert len(plan) == 1 and 'SEARCH' in plan[0] and 'idx_audit_log_task_id' in plan[0], (gate, plan)
            assert set(opened.values()) == {'audit_log', 'idx_audit_log_task_id'}
            index, = [cursor for cursor, name in opened.items() if name == 'idx_audit_log_task_id']
            register, = [r[3] for r in program if r[1] == 'Variable' and r[2] == args.index(key) + 1]
            seek, = [r for r in program if r[1] == 'SeekLE' and r[2] == index]
            stop, = [r for r in program if r[1] == 'IdxLT' and r[2] == index]
            prev, = [r for r in program if r[1] == 'Prev' and r[2] == index]
            assert seek[4] == stop[4] == register and seek[5] == stop[5] == '1'
            assert seek[0] < stop[0] == prev[3] < prev[0] < stop[3] == seek[3]
            assert not any(r[1] in ('Rewind', 'Last', 'Next', 'OpenEphemeral', 'OpenAutoindex', 'SorterOpen')
                           for r in program)
            test, = [r for r in program if r[1] == 'Ne' and r[3] == prev[0]]
            result, = [r for r in program if r[1] == 'ResultRow']
            decrement, = [r for r in program if r[1] == 'DecrJumpZero']
            assert stop[0] < test[0] < result[0] < decrement[0] < prev[0] < decrement[3]
            action_arg, = [r[3] for r in program if r[1] == 'Variable' and r[2] == args.index(action) + 1]
            column, = [r for r in program if r[1] == 'Column' and opened[r[2]] == 'audit_log'
                       and r[3] == action_column and stop[0] < r[0] < test[0]]
            assert {test[2], test[4]} == {column[4], action_arg}
            assert any(r[1:4] == ('Integer', limit, decrement[2]) for r in program)


def _writer_suffix(f, owner, logical, read, gate):
    """Probe only the three visible payloads in the actual deciding writer."""
    from runtime.orchestrator.launch_refusals import RefusalHistoryUnavailable
    assert f.db._lock._is_owned()
    key = owner.task.id
    rows = f.conn.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND "
                          "action='task_native_launch_boundary' ORDER BY id DESC LIMIT 3", (key,)).fetchall()
    actual = [json.loads(raw) for _, raw in reversed(rows)]
    assert [p['count'] for p in actual] == [1, 2, 3]
    for label, counts in (('saturated', [2, 3, 3]), ('clipped', [3, 3, 3]), ('gap', [1, 3, 3]),
                          ('wrong-actor', None), ('oversize', None),
                          ('alias', None), ('cause', None), ('partial', None), ('bad-start', None),
                          ('reset', None), ('other-owner', None)):
        f.conn.execute('SAVEPOINT visible_history').close()
        try:
            changed = json.loads(json.dumps(actual))
            if counts:
                for p, count in zip(changed, counts, strict=True):
                    p['count'] = count
            elif label == 'alias':
                changed[1]['attempt_id'] = changed[2]['attempt_id']
            elif label == 'cause':
                changed[1]['first_cause']['stage'] = 'other'
            elif label == 'other-owner':
                changed[-1]['logical_owner'] = 'a' * 64
            elif label in ('bad-start', 'reset'):
                changed[-1].update(kind='started', count=0)
                if label == 'reset':
                    for key_to_remove in ('first_cause', 'refusal', 'disposition'):
                        del changed[-1][key_to_remove]
            for p, (row_id, _) in zip(changed, reversed(rows), strict=True):
                value = json.dumps(p) if label != 'partial' else '{'
                if label == 'oversize' and row_id == rows[0][0]:
                    value = value.ljust(8193)
                    assert len(value.encode()) == 8193 and json.loads(value) == p
                f.conn.execute('UPDATE audit_log SET payload=? WHERE id=?', (value, row_id)).close()
            if label == 'wrong-actor':
                with closing(f.conn.execute("UPDATE audit_log SET agent='other' WHERE id=?", (rows[0][0],))) as cur:
                    assert cur.rowcount == 1
            writes = f.conn.total_changes
            try:
                result = read(owner, logical)
            except RefusalHistoryUnavailable:
                assert label in ('gap', 'alias', 'cause', 'partial', 'bad-start', 'wrong-actor', 'oversize'), label
            else:
                if label in ('reset', 'other-owner'):
                    assert not result
                else:
                    assert label in ('saturated', 'clipped') and result == changed[::-1], (gate, label)
            assert f.conn.total_changes == writes
        finally:
            f.conn.execute('ROLLBACK TO visible_history').close()
            f.conn.execute('RELEASE visible_history').close()
    assert read(owner, logical) == actual[::-1]
    print('SPENT latest three', gate, '2,3,3 3,3,3 gap alias cause partial bad-start reset other-owner',
          'wrong-actor oversize', flush=True)


async def _join_resume(f, generation, *, acknowledged, intercept=None):
    """Observe the actual request, release intent before discovery and matching acknowledgement."""
    from runtime.orchestrator import task_pause
    discover = task_pause.discover_root_pause_work
    observed, returned = [], []

    def control():
        with closing(_reader(f)) as peer:
            return peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                'WHERE root_task_id=?', (f.parent,)).fetchone()

    async def direct(org, queue, root_id, current):
        assert org is f.org and queue is f.queue and root_id == f.parent and current == generation + 2
        assert control() == (0, current, current)
        observed.append(current)
        if intercept is not None:
            # Resume logs discovery failures and still returns its control
            # update. Require the actual probe to have returned successfully.
            answer = await intercept(discover, current)
            returned.append(answer)
            return answer
        return await discover(org, queue, root_id, current)

    with patch.object(task_pause, 'discover_root_pause_work', direct):
        for i, action in enumerate(('pause', 'resume')):
            reply = await f.client.post(API + '/' + f.parent + '/' + action, headers=f.auth,
                                        json=dict(expected_generation=generation + i))
            assert reply.status_code == 200 and reply.json()['changed'] is True, reply.status_code
            projection = reply.json()['pause']
            assert projection['generation'] == generation + i + 1 and projection['held'] == (i == 0)
            if not i:
                assert control() == (1, generation + 1, None) and not observed
    assert observed == [generation + 2]
    if intercept is not None:
        assert returned == [acknowledged], (f.variant, returned)
    assert control() == (0, generation + 2, None if acknowledged else generation + 2)
    with closing(_reader(f)) as peer:
        assert peer.execute("SELECT action FROM audit_log WHERE task_id=? AND action IN "
                            "('task_paused','task_resumed') ORDER BY id DESC LIMIT 2", (f.parent,)).fetchall() == [
                                ('task_resumed',), ('task_paused',)]
    print('JOIN real Resume', f.mode, control(), 'pending', f.queue.untagged_pending('scratch', f.parent), flush=True)


def _close_refused(f: Any, runner: asyncio.Task) -> None:
    assert f.org._runner_tasks == {runner} and not f.org._native_task_users
    assert f.state.get_org('scratch') is f.org and not f.state.orgs_lock.locked()
    with patch.object(f.db, 'close', wraps=f.db.close) as closing_db:
        for operation in (f.org.close, lambda: f.state._assert_can_remove_org('scratch')):
            try:
                operation()
            except RuntimeError as exc:
                assert 'active_runners_in_flight' in str(exc), exc
            else:
                raise AssertionError('publication lost close custody')
        closing_db.assert_not_called()
    assert f.db.get_task(f.parent).block_kind == 'delegated'


async def _withdraw_paid(f: Any, operation: Any, stage: str, match: bool) -> None:
    """Submit the real callback, then raise while its worker is still active."""
    from runtime.daemon.queue import _publication_owner

    loop = asyncio.get_running_loop()
    submit = loop.call_soon_threadsafe
    queued, release, exited = asyncio.Event(), asyncio.Event(), asyncio.Event()
    allow_exit = threading.Event()
    pending, owners = [], []
    earlier = f.variant == 'ordinary-wiring-earlier'
    key = ('scratch', f.targets[1] if earlier else f.parent)
    expected = set() if match else {key}
    fail = f.variant in BOOT_ERRORS
    failure = OSError('private first receipt') if earlier else RuntimeError('private worker exit')
    available = f.queue.join_available
    rediscover = f.org.orchestrator._rediscover_returned

    def first(org, task, budget, **kwargs):
        if task == f.targets[0]:
            assert org is f.org and kwargs['reserved'] and not owners
            raise failure
        return available(org, task, budget, **kwargs)

    def broken(**kwargs):
        rediscover(**kwargs)
        assert owners and allow_exit.is_set()
        raise failure

    async def late(callback):
        queued.set()
        await release.wait()
        callback()
        exited.set()

    def delayed(callback, *args, **kwargs):
        owner = _publication_owner.get()
        if (owner is None or not getattr(callback, '__qualname__', '').endswith('.<locals>.' + stage)
                or not callback.__qualname__.startswith(('TaskQueue.publish_join.', '_Publication.send.'))):
            return submit(callback, *args, **kwargs)
        assert not owners and not args and not kwargs and not f.db._lock._is_owned()
        assert not f.queue._admission_lock._is_owned()
        assert owner.has_unretired_puts() and not owner.returned.is_set()
        owners.append(owner)
        submit(lambda: pending.append(loop.create_task(late(callback))))
        assert allow_exit.wait(8)
        raise OSError('private queued submission')

    missing = f.variant in BOOT_CALLBACKS and f.variant.endswith('-missing')
    with patch.object(loop, 'call_soon_threadsafe', delayed), ExitStack() as faults:
        if earlier:
            faults.enter_context(patch.object(f.queue, 'join_available', first))
        elif fail:
            faults.enter_context(patch.object(f.org.orchestrator, '_rediscover_returned', broken))
        runner = asyncio.ensure_future(operation())
        try:
            await asyncio.wait_for(queued.wait(), 30 if earlier else 10)
            owner, = owners
            if earlier:
                assert len(owner.task_puts) == 3 and owner.task_puts[0].done()
                assert owner.task_puts[0].exception() is failure
                assert not owner.task_puts[-1].done()
            assert f.queue._admission_reservations == expected
            _close_refused(f, runner)
            if not fail:
                runner.cancel()
            await asyncio.sleep(0)
            assert not runner.done() and not owner.returned.is_set()
            allow_exit.set()
            async with asyncio.timeout(4):
                while not owner.returned.is_set():
                    await asyncio.sleep(0)
            for _ in range(2):
                if not fail:
                    runner.cancel()
                await asyncio.sleep(0)
                assert not runner.done() and owner.has_unretired_puts()
                _close_refused(f, runner)
                assert f.queue._admission_reservations == expected
            assert not exited.is_set()
            if missing:
                result, = await asyncio.wait_for(asyncio.gather(runner, return_exceptions=True), 8)
                assert isinstance(result, TimeoutError) and result.args == ('publication_return_unknown',)
                assert owner.has_unretired_puts() and f.org._uncertain_publications == {runner: [owner]}
                assert f.queue._admission_reservations == expected
                _close_refused(f, runner)
                f.lost_runner = runner
        finally:
            allow_exit.set()
            release.set()
            results = await asyncio.gather(runner, *pending, return_exceptions=True)
        assert len(results) == 2 and results[1] is None and exited.is_set(), results
        if missing:
            assert f.queue._admission_reservations == expected and f.queue._join_observations[key].uncertain == 1
            _close_refused(f, runner)
            print('PAID retained callback', f.mode, expected, flush=True)
            return
        if fail:
            assert results[0] is failure, results
        else:
            assert runner.cancelled(), results
        assert exited.is_set() and not owner.has_unretired_puts() and not f.org._uncertain_publications
        assert not f.queue._admission_reservations and not f.queue._join_observations
        f.org._assert_runners_idle()
        print('PAID withdrawal', f.mode, stage, 'pending', match, 'owner joined', flush=True)


async def _paid_callback_fault(f: Any, control: Any) -> None:
    """Observe an actual effect before submission raises, or withhold callback return past drain."""
    from runtime.daemon.queue import _publication_owner
    from runtime.orchestrator.task_pause import discover_root_pause_work

    loop = asyncio.get_running_loop()
    submit = loop.call_soon_threadsafe
    queue, key = f.queue, ('scratch', f.parent)
    periodic = f.variant == 'missing-sweep'
    match = f.variant.endswith('-match')
    missing = f.variant in LOST_CALLBACK
    if match:
        await sweep_sequential(f.org, queue, publish=True)
    assert queue.untagged_pending(*key) == match
    if not periodic:
        reply = await f.client.post(API + '/' + f.parent + '/pause', headers=f.auth, json=dict(expected_generation=0))
        assert reply.status_code == 200 and reply.json()['changed'] and control() == (1, 1, None)
    pending, effects, owners = [], [], []
    queued, returned = asyncio.Event(), threading.Event()
    expected = set() if match else {key}
    puts, takes, entries = len(f.puts), len(f.takes), len(f.entries)
    check = queue.untagged_pending

    def observed(*args):
        value = check(*args)
        if queue._admission_lock._is_owned() and args == key:
            assert queue._admission_reservations == expected
            effects.append((value, len(f.puts) - puts))
        return value

    def delay(callback):
        pending.append(callback)
        queued.set()
        if not missing:
            try:
                callback()
            finally:
                returned.set()

    def post(callback, *args, **kwargs):
        owner = _publication_owner.get()
        if owner is None or getattr(callback, '__qualname__', '') != '_Publication.send.<locals>.deliver':
            return submit(callback, *args, **kwargs)
        assert not args and not kwargs and not owners and owner.has_unretired_puts()
        assert not f.db._lock._is_owned() and not queue._admission_lock._is_owned()
        owners.append(owner)
        submit(delay, callback)
        if not missing:
            assert returned.wait(8)
        raise OSError('private post-submission failure')

    with patch.object(loop, 'call_soon_threadsafe', post), patch.object(queue, 'untagged_pending', observed):
        if periodic:
            operation = sweep_sequential(f.org, queue, publish=True)
        else:
            operation = f.client.post(API + '/' + f.parent + '/resume', headers=f.auth,
                                      json=dict(expected_generation=1))
        request = asyncio.create_task(operation)
        try:
            await asyncio.wait_for(queued.wait(), 12)
            owner, = owners
            callback, = pending
            if missing:
                runner, = f.org._runner_tasks
                assert queue._admission_reservations == expected
                _close_refused(f, runner)
            response = await asyncio.wait_for(asyncio.shield(request), 12)
        finally:
            if not request.done():
                request.cancel()
                await asyncio.gather(request, return_exceptions=True)
    assert owner.returned.is_set() and (periodic or response.status_code == 200 and response.json()['changed'])
    assert len(f.takes) == takes and len(f.entries) == entries
    assert control() == ((0, 0, None) if periodic else (0, 2, 2))
    if missing:
        assert owner.has_unretired_puts() and runner.done()
        assert f.org._uncertain_publications == {runner: [owner]}
        assert queue._admission_reservations == expected and queue._join_observations[key].uncertain == 1
        assert len(f.puts) == puts and not effects
        _close_refused(f, runner)
        callback()  # Withdrawal won. Even late return cannot infer cleanup.
        assert list(queue._queue._queue) == [(*key, None)] * match and len(f.puts) == puts
        assert queue._admission_reservations == expected and queue._join_observations[key].uncertain == 1
        _close_refused(f, runner)
        f.lost_runner = runner
        print('PAID retained callback', f.mode, expected, control(), flush=True)
        return
    assert effects == [(True, int(not match))] and not owner.has_unretired_puts()
    assert not queue._admission_reservations and not queue._join_observations
    assert not f.org._uncertain_publications and not f.org._runner_tasks
    assert list(queue._queue._queue) == [(*key, None)]
    # A caught submission error cannot credit the effect. A complete new
    # pass must see that exact pending item and clear only the matching debt.
    assert await discover_root_pause_work(f.org, queue, f.parent, 2)
    assert control() == (0, 2, None) and len(f.puts) == puts + int(not match)
    print('PAID entry won, debt retained then acknowledged on fresh match', f.mode, effects, flush=True)


async def _fast_take(f: Any, control: Any, receipts: Any) -> None:
    """Lose delivery between the successful loop action and the root writer."""
    from runtime.daemon.queue import _NativeWork
    from runtime.orchestrator.task_pause import discover_root_pause_work

    queue, key = f.queue, ('scratch', f.parent)
    match = f.variant.endswith('-match')
    failed = f.variant in FAILED_TAKES
    during_update = f.variant.startswith('fast-write-')
    store = f.db._task_pause_store
    update = store.write_control_uncommitted
    if match:
        await sweep_sequential(f.org, queue, publish=True)
    assert queue.untagged_pending(*key) == match
    before, attempts, history = _watermark(f), _attempts(f), receipts()
    assert len(history) == 2
    loop, placed, release = asyncio.get_running_loop(), asyncio.Event(), threading.Event()
    publish, submit = queue.publish_join, loop.run_in_executor
    error = RuntimeError('private paid dispatch submission failed')
    outcomes = []

    def action(*args, **kwargs):
        assert args[1] == f.parent and kwargs['reserved'] == (not match)
        answer = publish(*args, **kwargs)
        assert answer and queue.untagged_pending(*key)
        assert not f.db._lock._is_owned() and not queue._admission_lock._is_owned()
        if not during_update:
            loop.call_soon_threadsafe(placed.set)
            assert release.wait(12)
        outcomes.append((answer, queue.untagged_pending(*key)))
        return answer

    def provisional(sql, args):
        cursor = update(sql, args)
        if during_update and 'SET release_pending_generation=NULL' in sql:
            assert args == (f.parent,) and cursor.rowcount == 1 and f.conn.in_transaction
            assert f.db._lock._is_owned() and not queue._admission_lock._is_owned()
            assert store.row_uncommitted(f.parent)['release_pending_generation'] is None
            loop.call_soon_threadsafe(placed.set)
            assert release.wait(12)
        return cursor

    def interrupted(executor, fn, *args):
        if getattr(fn, '__func__', None) is _NativeWork.dispatch:
            work = fn.__self__
            assert failed and work.attachment is f.org and work.item == (*key, None)
            f.retained_failure = work
            raise error
        return submit(executor, fn, *args)

    with patch.object(queue, 'publish_join', action), patch.object(loop, 'run_in_executor', interrupted), \
            patch.object(store, 'write_control_uncommitted', provisional):
        prior = asyncio.create_task(_join_resume(f, 0, acknowledged=False))
        try:
            await asyncio.wait_for(placed.wait(), 15)
            assert control() == (0, 2, 2) and list(queue._queue._queue) == [(*key, None)]
            assert queue._admission_reservations == (set() if match or during_update else {key})
            observation, = queue._join_observations.values()
            token = observation.stamp
            f.drop = not failed
            f.permits.release()
            await _worker_returned(f)
            await asyncio.wait_for(queue._queue.join(), 4)
            assert not queue._pending_counts and observation.stamp is not token
            if failed:
                work = f.retained_failure
                assert work.failures == [error] and work.task.done() and work.run is None
                assert work in f.org._native_task_users and work in queue._native_work
            else:
                assert f.dropped == (key, {}, 0, int(not match and not during_update), 0)
                queue.assert_native_idle()
            _no_entry(f, before, attempts, puts=int(not match))
            assert receipts() == history
            print('PAID fast take before credit', f.mode, 'failed', failed, 'debt', control(), flush=True)
        finally:
            release.set()
            await prior
    assert outcomes == [(True, during_update)] and control() == (0, 2, 2)
    assert not queue._join_observations and not queue._admission_reservations
    assert await discover_root_pause_work(f.org, queue, f.parent, 2)
    assert control() == (0, 2, 2 if failed else None)
    assert list(queue._queue._queue) == [(*key, None)] * (not failed)
    _no_entry(f, before, attempts, puts=int(not match) + int(not failed))
    print('PAID fast take fresh pass', f.mode, control(), flush=True)


async def _paid_reuse(f: Any, control: Any, receipts: Any) -> None:
    """Retire a second debit before grant or inside the final unlocked gap."""
    from runtime.orchestrator.task_pause import discover_root_pause_work

    queue, key = f.queue, ('scratch', f.parent)
    loop, selected, go = asyncio.get_running_loop(), asyncio.Event(), threading.Event()
    publish = queue.publish_join
    before, history = _attempts(f), receipts()
    assert len(history) == 1 and list(queue._queue._queue) == [(*key, None)]
    old, results = [], []
    after_grant = f.phase == 'boot'
    gates = (f.org.workflow_authority._async_writer_lock, f.org.teams_lock, f.org.db_lock)

    def matched(bridge, task, observed, proof, *, verify, **kwargs):
        if kwargs['reserved']:
            return publish(bridge, task, observed, proof, verify=verify, **kwargs)
        assert task == f.parent and not f.db._lock._is_owned() and len(proof.payments) == 1

        def wait():
            assert not f.db._lock._is_owned() and not queue._admission_lock._is_owned()
            assert all(gate.locked() == after_grant for gate in gates)
            old.append(observed)
            loop.call_soon_threadsafe(selected.set)
            assert go.wait(15)

        def verified():
            current = verify()
            assert after_grant and current == proof
            wait()
            return current

        if not after_grant:
            wait()
        result = publish(bridge, task, observed, proof, verify=verified, **kwargs)
        assert time.monotonic() < proof.budget.deadline, 'expired instead of invalidated'
        results.append(result)
        return result

    with patch.object(queue, 'publish_join', matched):
        prior = asyncio.create_task(_join_resume(f, 0, acknowledged=False))
        try:
            await asyncio.wait_for(selected.wait(), 15)
            observation, stamp = old[0]
            assert queue._join_observations[key] is observation and observation.stamp is stamp
            assert control() == (0, 2, 2)
            f.permits.release()
            await _worker_returned(f)
            await asyncio.wait_for(queue._queue.join(), 5)
            _idle(f)
            assert not queue._pending_counts and observation.stamp is not stamp
            assert len(receipts()) == 2 and receipts()[:1] == history
            if after_grant:
                assert all(gate.locked() for gate in gates)
                await f.startup.aclose()
                assert f.join_effects == [f.parent] and all(gate.locked() for gate in gates)
            else:
                await sweep_sequential(f.org, queue, publish=True)
            assert list(queue._queue._queue) == [(*key, None)] and queue._join_observations[key] is observation
            assert _attempts(f) == (before[0]+1, before[1]+1, *before[2:])
        finally:
            go.set()
            await prior
    assert results == [False] and not queue._join_observations and control() == (0, 2, 2)
    assert await discover_root_pause_work(f.org, queue, f.parent, 2)
    assert control() == (0, 2, None) and _attempts(f) == (before[0]+1, before[1]+1, *before[2:])
    print('PAID retired and replaced, old match vetoed, fresh match credited', f.mode, flush=True)


async def _paid_challenges(f: Any, discover: Any, generation: int, match: bool) -> None:
    from runtime.infrastructure.async_work import joined_thread
    from runtime.orchestrator import canonical_roster as roster

    loop = asyncio.get_running_loop()
    org, queue = f.org, f.queue
    authority = org.workflow_authority
    gates = (authority._async_writer_lock, org.teams_lock, org.db_lock)
    original = _watermark(f), _attempts(f)

    def attempt():
        return discover(org, queue, f.parent, generation)

    def refused():
        assert (_watermark(f), _attempts(f)) == original
        assert not queue._admission_reservations and not queue._join_observations
        assert list(queue._queue._queue) == [('scratch', f.parent, None)] * match
        with closing(_reader(f)) as peer:
            assert peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                'WHERE root_task_id=?', (f.parent,)).fetchone() == (0, generation, generation)

    for stage in ('start', 'deliver'):
        await _withdraw_paid(f, attempt, stage, match)
        refused()
    for gate in gates:
        async with gate:
            assert await attempt()
        refused()
    print('PAID busy gates', f.mode, flush=True)

    def progress():
        db = f.state.orgs['peer'].db
        row = db.insert_audit_log('other', 'peer', 'independent_commit', {})
        with closing(sqlite3.connect(db.db_path.as_uri() + '?mode=ro', uri=True)) as reader:
            assert reader.execute('SELECT action FROM audit_log WHERE id=?', (row,)).fetchone() == ('independent_commit',)
        return row

    canonical = roster.canonical_roster
    publish = queue.publish_join
    for busy in ('roster', 'db'):
        entered, requesting = asyncio.Event(), asyncio.Event()
        held, unlock = threading.Event(), threading.Event()
        workers, actual = [], []

        def hold():
            with canonical(f.root) if busy == 'roster' else f.db._lock:
                held.set()
                assert unlock.wait(8)

        def guarded(*args, verify, **kwargs):
            def second():
                assert not f.db._lock._is_owned() and not queue._admission_lock._is_owned()
                workers.append(threading.get_ident())
                loop.call_soon_threadsafe(entered.set)
                assert held.wait(4)
                return verify()
            return publish(*args, verify=second, **kwargs)

        @contextmanager
        def observed(root, **kwargs):
            contender = threading.get_ident() in workers and not requesting.is_set()
            if contender:
                assert not f.db._lock._is_owned() and root == f.root
                loop.call_soon_threadsafe(requesting.set)
            with canonical(root, **kwargs):
                yield

        @contextmanager
        def fence(namespace, stamp):
            assert authority._publisher_lock._is_owned()
            with publisher(namespace, stamp) as current:
                actual.append(current)
                yield current

        publisher = authority.publication_current
        with patch.object(roster, 'canonical_roster', observed), patch.object(queue, 'publish_join', guarded), \
                patch.object(authority, 'publication_current', fence), authority._publisher_lock:
            runner = asyncio.create_task(attempt())
            holder = None
            try:
                await asyncio.wait_for(entered.wait(), 10)
                worker, = workers
                assert worker != threading.get_ident() and all(g.locked() for g in gates)
                holder = asyncio.create_task(joined_thread(hold))
                await asyncio.wait_for(requesting.wait(), 5)
                if busy == 'db':
                    async with asyncio.timeout(3):
                        while True:
                            with f.db._lock._metadata:
                                if worker in f.db._lock._waiters:
                                    break
                            await asyncio.sleep(0)
                tick = asyncio.Event()
                loop.call_soon(tick.set)
                await tick.wait()
                row = await joined_thread(progress)
                if busy == 'roster':
                    def write():
                        with f.db._lock, f.conn, closing(f.conn.execute(
                                'UPDATE tasks SET brief=brief WHERE id=?', (f.children[0],))) as cursor:
                            assert cursor.rowcount == 1 and f.conn.in_transaction
                    await joined_thread(write)
                    assert await runner and not actual
                assert not holder.done()
            finally:
                unlock.set()
                await asyncio.gather(runner, *([holder] if holder else []))
            if busy == 'db':
                assert actual == [False] and runner.result()
        assert not any(g.locked() for g in gates)
        refused()
        print('PAID contention', f.mode, busy, worker, row, 'reentry', actual, flush=True)


async def _paid_control(f: Any, control: Any, receipts: Any) -> None:
    """Order a serving Pause or mixed cancellation against the real Resume action."""
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows.sequential_refusals import HistoryRefusal

    operation, order, action = f.variant.split('-')
    cancel, after, match = operation == 'cancel', order == 'after', action == 'match'
    org, queue, key = f.org, f.queue, (f.org.slug, f.parent)
    loop = asyncio.get_running_loop()
    gate = org.workflow_authority._async_writer_lock if cancel else org.db_lock
    selected, waiting = asyncio.Event(), asyncio.Event()
    proceed, committed = threading.Event(), threading.Event()
    publish, pending, acquire = queue.publish_join, queue.untagged_pending, gate.acquire
    facts, proofs, effects = [], [], []
    if match:
        await sweep_sequential(org, queue, publish=True)
    assert pending(*key) == match
    original, counts, paid = _watermark(f), _attempts(f), receipts()
    assert len(paid) == 2

    async def post(name, generation):
        body = dict(rationale='Private paid control') if name == 'cancel' else dict(expected_generation=generation)
        response = await f.client.post(API + '/' + f.parent + '/' + name, headers=f.auth, json=body)
        assert response.status_code == 200, (name, response.status_code)
        result = response.json()
        if name == 'cancel':
            assert result['cancelled'] == [f.parent] and not result['killed']
        else:
            assert result['changed']

    def stop():
        assert not f.db._lock._is_owned() and not queue._admission_lock._is_owned()
        loop.call_soon_threadsafe(selected.set)
        assert proceed.wait(15)

    def publishing(bridge, task, observed, proof, *, verify, reserved):
        assert task == f.parent and reserved != match and len(proof.payments) == 2
        if not after:
            stop()

        def verified():
            try:
                actual = verify()
            except HistoryRefusal as exc:
                proofs.append(exc.code)
                raise
            proofs.append(bool(actual))
            if after:
                assert actual == proof and gate.locked()
                stop()
            return actual

        answer = publish(bridge, task, observed, proof, verify=verified, reserved=reserved)
        facts.append(answer)
        if after:
            assert committed.wait(15)
        return answer

    def measured(*args):
        result = pending(*args)
        if args == key and queue._admission_lock._is_owned():
            assert gate.locked() and waiting.is_set() and not committed.is_set()
            effects.append((result, len(f.puts) - counts[0]))
        return result

    async def competing():
        assert gate.locked() and not effects
        waiting.set()
        return await acquire()

    await post('pause', 0)
    assert control() == (1, 1, None)
    with ExitStack() as stack:
        stack.enter_context(patch.object(queue, 'publish_join', publishing))
        stack.enter_context(patch.object(queue, 'untagged_pending', measured))
        runner = asyncio.create_task(post('resume', 1))
        writer = None
        try:
            await asyncio.wait_for(selected.wait(), 15)
            assert control() == (0, 2, 2) and not effects
            assert queue._admission_reservations == (set() if match else {key})
            if after:
                stack.enter_context(patch.object(gate, 'acquire', competing))
                writer = asyncio.create_task(post(operation, 2))
                await asyncio.wait_for(waiting.wait(), 5)
                assert not writer.done() and control() == (0, 2, 2)
                proceed.set()
                await writer
            else:
                await post(operation, 2)
            assert effects == [(True, int(not match))] * after
            with closing(_reader(f)) as peer:
                changes = peer.execute("SELECT action FROM audit_log WHERE task_id=? AND action IN "
                                       "('task_paused','task_resumed','task_cancelled') ORDER BY id", (f.parent,)).fetchall()
                assert changes == [('task_paused',), ('task_resumed',), ('task_cancelled' if cancel else 'task_paused',)]
                status, steps, sid = peer.execute('SELECT status,orchestration_step_count,current_session_id '
                                                 'FROM tasks WHERE id=?', (f.parent,)).fetchone()
                assert status == ('cancelled' if cancel else 'in_progress') and (steps, sid) == (3, f.previous)
            assert not runner.done()
        finally:
            committed.set()
            proceed.set()
            await asyncio.gather(runner, *([writer] if writer else []))
    # A held root raises at the second read, a cancelled source has no join.
    assert proofs == ([after] if after or cancel else ['ordinary_join']), (proofs, facts)
    assert facts == ([after] if after or cancel else []), facts
    assert not queue._admission_reservations and not queue._join_observations
    assert control() == ((0, 2, 2) if cancel else (1, 3, None))
    assert list(queue._queue._queue) == [(*key, None)] * (after or match)
    with patch.object(TaskInvocation, '_price_admission', autospec=True,
                      side_effect=TaskInvocation._price_admission) as price:
        if after or match:
            await _without_callback(f, f.parent)
        assert not price.called and not queue._pending_counts
    assert _attempts(f) == (counts[0] + int(after and not match), counts[1] + int(after or match), *counts[2:])
    assert receipts() == paid
    current = _watermark(f)
    assert all(current[k] == original[k] for k in ('starts', 'results', 'bindings', 'deliveries', 'spent', 'inbox'))
    print('PAID control', f.mode, changes, effects, 'debt', control(), flush=True)
    if not cancel:
        await post('resume', 3)
        assert control() == (0, 4, None) and list(queue._queue._queue) == [(*key, None)]
        assert _watermark(f) == original and receipts() == paid


def _compensated_writers(f: Any) -> None:
    # Publishing the compensated snapshot does not settle either native
    # writer. Inspect their original audit identities on both sides of boot.
    with closing(_reader(f)) as peer:
        histories = {}
        for task, payload in peer.execute("SELECT task_id,payload FROM audit_log WHERE "
                                          "action='team_move_native_writer' ORDER BY id"):
            record = json.loads(payload)
            assert task == 'config:team-move-writer:' + record['writer_id']
            histories.setdefault((task, record['publisher']), []).append(record['state'])
        unknown = sorted((publisher, states) for (_, publisher), states in histories.items() if 'unknown' in states)
        assert unknown == [('org_settings', ['active', 'unknown']),
                           ('put_org_settings:reviewer_agents', ['active', 'unknown'])], unknown
        print('PAID compensated native writers', unknown, flush=True)


async def _paid_writers(f: Any, discover: Any, generation: int, match: bool) -> None:
    """Order real served writes against selection, the loop effect and release credit."""
    from runtime.daemon.routes import settings
    from runtime.orchestrator.prompt_loader import load_agent_with_revision

    org, queue = f.org, f.queue
    loop = asyncio.get_running_loop()
    authority = org.workflow_authority
    gate = authority._async_writer_lock
    key = org.slug, f.parent
    reserved = set() if match else {key}
    source = f.root / 'org/agents' / (MANAGER + '.md')
    original = source.read_bytes()
    watermark, attempts = _watermark(f), _attempts(f)
    publish, pending = queue.publish_join, queue.untagged_pending
    route = '/api/v1/orgs/scratch/'

    def pointer():
        with closing(_reader(f)) as peer:
            version, digest, state, journal, committed, installed = peer.execute(
                'SELECT p.current_generation,p.snapshot_digest,p.state,j.generation,j.snapshot_digest,j.state '
                'FROM workflow_authority_pointers p JOIN workflow_publication_journals j ON j.id=p.journal_id '
                'WHERE p.namespace=?', (authority.namespace,)).fetchone()
            assert (version, digest) == (journal, committed) and installed == 'cache_installed'
            assert peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                'WHERE root_task_id=?', (f.parent,)).fetchone() == (0, generation, generation)
            return version, digest, state

    def ready():
        version, digest, state = pointer()
        assert state == 'ready' and authority._cache[authority.namespace] == (version, digest)
        return version

    async def reviewer(names):
        version = ready()
        response = await f.client.put(route + 'settings/org', headers=f.auth, json=dict(reviewer_agents=names))
        assert response.status_code == 200 and response.json()['org']['reviewer_agents'] == names, response.status_code
        with closing(_reader(f)) as peer:
            pair = dict(peer.execute("SELECT section,value_json FROM org_settings WHERE section IN "
                                     "('reviewer_agents','reviewer_agents_policy')"))
            assert json.loads(pair['reviewer_agents']) == names
            assert json.loads(pair['reviewer_agents_policy']) == {'version': 2}
        assert ready() > version

    async def manager(model):
        version = ready()
        response = await f.client.put(route + f'agents/{MANAGER}/model', headers=f.auth,
                                      json=dict(model=model, expected_executor='codex'))
        assert response.status_code == 200 and response.json()['after'] == model, response.status_code
        agent, revision = load_agent_with_revision(org.orchestrator._paths, MANAGER)
        assert agent.model == model and revision == hashlib.sha256(source.read_bytes()).hexdigest()
        assert (source.read_bytes() == original) == (model == 'gpt-5-target') and ready() > version

    # The injected error deliberately retains two UNKNOWN owners. Give it
    # a separate file so the healthy writers still require an idle reopen.
    cuts = (('compensated', 'after') if f.variant in COMPENSATED else
            ('before', 'missing', 'fenced', 'changed', 'republished', 'detached', 'stopping', 'after'))
    for cut in cuts:
        selected, entered, decided = asyncio.Event(), asyncio.Event(), asyncio.Event()
        proceed, finish = threading.Event(), threading.Event()
        acquire, write = gate.acquire, settings.write_org_setting_to_db
        effects, answers, proofs, stamps = [], [], [], []
        version = ready()

        def stop():
            assert not f.db._lock._is_owned() and not queue._admission_lock._is_owned()
            loop.call_soon_threadsafe(selected.set)
            assert proceed.wait(12)

        def publishing(bridge, task, observed, proof, *, verify, **kwargs):
            assert task == f.parent and kwargs['reserved'] == (not match)
            assert proof.authority[2][0] == version and len(proof.payments) == 2
            if cut == 'before':
                stop()

            def verified():
                actual = verify()
                proofs.append(bool(actual))
                if cut != 'before':
                    assert actual == proof and gate.locked() and org.teams_lock.locked() and org.db_lock.locked()
                    stop()
                return actual

            answer = publish(bridge, task, observed, proof, verify=verified, **kwargs)
            answers.append(answer)
            loop.call_soon_threadsafe(decided.set)
            if cut == 'after':
                assert finish.wait(12)
            return answer

        def effect(*args):
            result = pending(*args)
            if args == key and queue._admission_lock._is_owned():
                assert authority._publisher_lock._is_owned() and gate.locked()
                assert queue._admission_reservations == reserved and not f.db._lock._is_owned()
                effects.append((result, len(f.puts) - attempts[0]))
            return result

        @contextmanager
        def current(namespace, stamp):
            with check(namespace, stamp) as ok:
                stamps.append((stamp[0], ok))
                yield ok

        def writing(*args, **kwargs):
            if not kwargs.get('validate_only'):
                assert authority._publisher_lock._is_owned() and authority.namespace not in authority._cache
                if cut == 'compensated':
                    raise settings.OrgConfigError('private refusal after fence')
                loop.call_soon_threadsafe(entered.set)
                assert finish.wait(12)
            return write(*args, **kwargs)

        async def waiting():
            assert gate.locked() and not effects
            entered.set()
            return await acquire()

        check = authority.publication_current
        with ExitStack() as stack:
            stack.enter_context(patch.object(queue, 'publish_join', publishing))
            stack.enter_context(patch.object(queue, 'untagged_pending', effect))
            stack.enter_context(patch.object(authority, 'publication_current', current))
            runner = asyncio.create_task(discover(org, queue, f.parent, generation))
            writer = None
            try:
                await asyncio.wait_for(selected.wait(), 15)
                assert queue._admission_reservations == reserved and not effects
                assert not queue._reserve_bounded_enqueue(*key)
                if cut == 'before':
                    await manager('gpt-5-saved')
                elif cut == 'missing':
                    stack.enter_context(patch.dict(authority._cache, clear=True))
                elif cut == 'detached':
                    stack.enter_context(patch.object(org.orchestrator, '_queue', None))
                elif cut == 'stopping':
                    stack.enter_context(patch.object(queue, '_stopping', True))
                elif cut == 'fenced':
                    stack.enter_context(patch.object(settings, 'write_org_setting_to_db', writing))
                    writer = asyncio.create_task(reviewer(['s3_alt']))
                    await asyncio.wait_for(entered.wait(), 5)
                    assert pointer()[2] == 'fenced' and authority.namespace not in authority._cache
                elif cut == 'changed':
                    await reviewer(['s3_review'])
                elif cut == 'republished':
                    prior = pointer()
                    await reviewer([])
                    assert pointer()[1:] == prior[1:]
                elif cut == 'compensated':
                    prior = pointer()
                    prior_pair = f.db.get_reviewer_agents_pair()
                    with patch.object(settings, 'write_org_setting_to_db', writing):
                        reply = await f.client.put(route + 'settings/org', headers=f.auth,
                                                   json=dict(reviewer_agents=['s3_alt']))
                    assert reply.status_code == 422 and 'private refusal after fence' in reply.text
                    assert ready() == prior[0] + 1 and pointer()[1:] == prior[1:]
                    assert f.db.get_reviewer_agents_pair() == prior_pair
                    with closing(_reader(f)) as peer:
                        assert peer.execute('SELECT j.publisher FROM workflow_authority_pointers p JOIN '
                                            'workflow_publication_journals j ON j.id=p.journal_id '
                                            'WHERE p.namespace=?', (authority.namespace,)).fetchone() == (
                                                'put_org_settings:reviewer_agents:compensation',)
                    _compensated_writers(f)
                else:
                    stack.enter_context(patch.object(gate, 'acquire', waiting))
                    writer = asyncio.create_task(manager('gpt-5-saved'))
                    await asyncio.wait_for(entered.wait(), 5)
                    assert not writer.done() and source.read_bytes() == original
                proceed.set()
                await asyncio.wait_for(decided.wait(), 8)
                if cut == 'after':
                    assert effects == [(True, int(not match))]
                    await writer
                    assert ready() > version and not runner.done()
            finally:
                proceed.set()
                finish.set()
                await asyncio.gather(runner, *([writer] if writer else []))
        assert runner.result() and answers == [cut == 'after'] and proofs == [cut != 'before']
        assert stamps == ([] if cut in ('before', 'detached') else [(version, cut in ('after', 'stopping'))])
        assert not queue._join_observations and not queue._admission_reservations
        assert not gate.locked() and not org.teams_lock.locked() and not org.db_lock.locked()
        _no_entry(f, watermark, attempts, puts=int(not match and cut == 'after'), takes=0)
        assert list(queue._queue._queue) == [(*key, None)] * (match or cut == 'after')
        if cut != 'after':
            assert not effects
        print('PAID writer', f.mode, cut, version, ready(), stamps, answers, effects, 'debt', generation, flush=True)
        if cut in ('before', 'after'):
            await manager('gpt-5-target')
        elif cut in ('fenced', 'changed'):
            await reviewer([])


async def _paid_threads(f: Any, discover: Any, generation: int) -> bool:
    from runtime.orchestrator import authority, ordinary_return

    loop = threading.get_ident()
    match = f.variant.endswith('-match')
    bridge = f.org.orchestrator._workflow_continuation
    if match:
        await sweep_sequential(f.org, f.queue, publish=True)
    if f.variant in PAID_WRITERS:
        await _paid_writers(f, discover, generation, match)
        # The first effect won. Re-read the original pending item and
        # acknowledge only under the new, settled publication.
        match = True
    assert f.queue.untagged_pending('scratch', f.parent) == match
    before = len(f.puts)
    if f.variant.startswith('paid-race-'):
        await _paid_challenges(f, discover, generation, match)
    paid = bridge._paid_join
    proof = ordinary_return._Dispatch.completed_join
    route = authority._classify_generation_enqueue
    entered, proofs, routes = [], [], []

    def publish(*args: Any, **kwargs: Any) -> bool:
        assert kwargs['resume'] and args[1] == f.parent and not f.db._lock._is_owned()
        entered.append(threading.get_ident())
        return paid(*args, **kwargs)

    def measured(reader: Any, *args: Any, **kwargs: Any) -> Any:
        if reader.source == f.parent:
            assert f.db._lock._is_owned() and f.conn.in_transaction
            proofs.append(threading.get_ident())
        return proof(reader, *args, **kwargs)

    def classify(orch: Any, task_id: str) -> str:
        if task_id == f.parent:
            routes.append(threading.get_ident())
        return route(orch, task_id)

    with patch.object(bridge, '_paid_join', publish), patch.object(ordinary_return._Dispatch, 'completed_join', measured), \
            patch.object(authority, '_classify_generation_enqueue', classify):
        answer = await discover(f.org, f.queue, f.parent, generation)
    assert answer and len(f.puts) == before + int(not match)
    assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
    print('PAID threads', f.mode, 'put delta', len(f.puts) - before, 'loop', loop,
          'worker', entered, 'proofs', proofs, 'routing', routes, flush=True)
    assert len(entered) == 1 and loop not in entered
    assert len(proofs) == 3 and len(routes) == 2 and set(proofs + routes) == set(entered)
    return answer


async def _prior_wait_charge(f: Any) -> None:
    from runtime.infrastructure.task_pause_controls import JournalCapacity

    # The control after consuming the notice has its own real allowance.
    # Restore capacity, let that control reach the actual delegate, then
    # lose the later original wake after tracked removal.
    store = f.db._task_pause_store
    price = store.price_uncommitted
    denied = []

    def full(row, **kwargs):
        if row['journal']['entries']:
            entry, = row['journal']['entries']
            assert entry['task_id'] == f.parent and entry['fingerprint']['count'] == 2
            denied.append(entry['id'])
            raise JournalCapacity
        return price(row, **kwargs)

    purpose = _event_identity(f)
    assert purpose[1] == 2 and purpose[3] and not purpose[4]
    del f.step, f.previous
    before = _watermark(f)
    with patch.object(store, 'price_uncommitted', full):
        await _without_callback(f, f.parent)
    await _drained(f)
    with closing(_reader(f)) as peer:
        f.wait_charge, = peer.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND "
            "action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'", (f.parent,))
    charge = json.loads(f.wait_charge[1])
    assert denied == [charge['invocation_id']] and charge['count'] == 1 and before == _watermark(f)
    await sweep_sequential(f.org, f.queue, publish=True)
    assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
    print('JOIN earlier control paid', f.mode, f.wait_charge[0], flush=True)


async def _unpaid_join(f):
    assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
    before = _watermark(f), _attempts(f)
    await _advance(f, 'loss', drop=True)
    await _drained(f)
    _no_entry(f, *before)
    with closing(_reader(f)) as peer:
        charges = peer.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND action='task_native_launch_boundary' "
                               "AND json_extract(payload,'$.kind')='refused'", (f.parent,)).fetchall()
        if f.loss == 'prior-unpaid':
            step, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='orchestration_step' "
                                 "AND json_extract(payload,'$.step_number')=3", (f.parent,)).fetchone()
            assert charges == [f.wait_charge] and charges[0][0] < step
        else:
            assert not charges
    if f.scenario == 'recovered-then':
        await asyncio.to_thread(f.earlier_member)
    for resume in (False, True):
        f.wake.reset_mock()
        if resume:
            await _join_resume(f, 0, acknowledged=True)
        else:
            await sweep_sequential(f.org, f.queue, publish=True)
        assert any(call.args[0] == f.parent and call.kwargs.get('recover')
                   and bool(call.kwargs.get('resume')) == resume for call in f.wake.call_args_list)
        assert not f.queue._queue.qsize() and not f.queue.untagged_pending('scratch', f.parent)
        _no_entry(f, *before)
        _idle(f)
    print('JOIN tracked first loss, no join debit, no inferred wake', f.mode, flush=True)


async def _join_debt(f: Any, control: Any, rehold: bool) -> None:
    """The acknowledgement must follow a real, serviceable untagged put."""
    from runtime.orchestrator.task_pause import TaskInvocation, discover_root_pause_work
    from runtime.orchestrator import ordinary_return

    bridge = f.org.orchestrator._workflow_continuation
    queue, slug, key = f.queue, f.org.slug, f.parent
    before = _watermark(f)
    loop = asyncio.get_running_loop()
    entered, release = asyncio.Event(), threading.Event()
    store = f.db._task_pause_store

    def parked() -> None:
        assert not f.db._lock._is_owned() and not queue._admission_lock._is_owned()
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(25)

    if rehold:
        assert store.control(key, held=True, expected_generation=0, actor='founder', sessions=f.org.sessions)
        assert store.control(key, held=False, expected_generation=1, actor='founder', sessions=f.org.sessions)
        assert control() == (0, 2, 2)
        wake = bridge.wake

        def returned(*args: Any, **kwargs: Any) -> bool:
            answer = wake(*args, **kwargs)
            if args[0] == key and kwargs.get('resume') and not entered.is_set():
                assert answer and list(queue._queue._queue) == [(slug, key, None)]
                parked()
            return answer

        with patch.object(bridge, 'wake', returned):
            prior = asyncio.create_task(discover_root_pause_work(f.org, queue, key, 2))
            try:
                await asyncio.wait_for(entered.wait(), 15)
                assert control() == (0, 2, 2)
                assert store.control(key, held=True, expected_generation=2, actor='founder', sessions=f.org.sessions)
                assert control() == (1, 3, None)
                with patch.object(TaskInvocation, '_price_admission', autospec=True,
                                  side_effect=TaskInvocation._price_admission) as price:
                    await _without_callback(f, key)
                    assert not price.called and before == _watermark(f) and not queue._pending_counts
                assert store.control(key, held=False, expected_generation=3, actor='founder', sessions=f.org.sessions)
                assert control() == (0, 4, 4)
            finally:
                release.set()
                assert await prior
        assert control() == (0, 4, 4) and not queue._pending_counts
        assert await discover_root_pause_work(f.org, queue, key, 4)
        assert control() == (0, 4, None) and queue.untagged_pending(slug, key)
        print('JOIN rehold after put, old pass preserved g+4', f.mode, flush=True)
        return

    async def race(discover: Any, generation: int) -> bool:
        from dataclasses import replace

        reserve = queue._reserve_bounded_enqueue
        admissions = []
        selection = bridge.ordinary_delivery

        # Force an otherwise intact streak to precede the very last
        # required report. Keep the payment bytes and the task key fixed.
        with closing(sqlite3.connect(f.db_path, timeout=0)) as peer:
            assert peer.execute('PRAGMA journal_mode').fetchone() == ('wal',)
            member = f.next_leg if f.scenario == 'recovered-then' else f.children[0]
            report, = peer.execute("SELECT max(id) FROM audit_log WHERE task_id=? AND action='completion_report'",
                                   (member,)).fetchone()
            charges = peer.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND "
                                   "action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused' "
                                   "ORDER BY id", (key,)).fetchall()
            assert len(charges) == 2 and report < charges[0][0]
            late, = peer.execute('SELECT max(id)+1 FROM audit_log').fetchone()
            with peer:
                assert peer.execute("UPDATE audit_log SET id=? WHERE id=?", (late, report)).rowcount == 1
            checked = []
            verify = ordinary_return._Dispatch.join_payments

            def payments(reader, rows, after, invocation):
                assert invocation is None and after == late and [(r['id'], r['payload']) for r in rows] == charges
                checked.append(after)
                return verify(reader, rows, after, invocation)

            try:
                with patch.object(ordinary_return._Dispatch, 'join_payments', payments):
                    await sweep_sequential(f.org, queue, publish=True)
                    assert await discover(f.org, queue, key, generation)
                    assert checked == [late, late] and not queue._pending_counts and control() == (0, 2, 2)
            finally:
                with peer:
                    assert peer.execute("UPDATE audit_log SET id=? WHERE id=?", (report, late)).rowcount == 1
        assert before == _watermark(f)
        print('JOIN pre-report debit refused by sweep and Resume', f.mode, charges[0][0], late, flush=True)

        def displaced(*args: Any, **kwargs: Any) -> tuple:
            event, (roster, actual) = selection(*args, **kwargs)
            assert not event and len(actual.payments) == 2
            # Stale captured result, with current task, charges and fanout
            # completely unchanged. The actual put must recheck selection.
            changed = (*actual.identity[:11], -1, *actual.identity[12:])
            return event, (roster, replace(actual, identity=changed))

        with patch.object(bridge, 'ordinary_delivery', side_effect=displaced) as stale:
            await sweep_sequential(f.org, queue, publish=True)
            assert stale.call_count == 1 and not queue._pending_counts
            assert await discover(f.org, queue, key, generation)
            assert stale.call_count == 2 and control() == (0, 2, 2)
        assert not queue._pending_counts and not queue._admission_reservations
        # Keep the charged identity, varying only contrary live custody.
        charge = json.loads(charges[-1][1])
        identity, sid = charge['invocation_id'], charge['session_id']
        # In this contradictory reader image, even a settled logical
        # producer cannot release execution uncertainty. The two real paid
        # receipts are unchanged and no live work obscures the journal veto.
        assert (f.rolled_back['id'], f.rolled_back['session_id']) == (identity, sid)
        assert not queue._native_work and not f.org._native_task_users
        unknown = dict(f.rolled_back, phase='unknown', context=dict(execution_unknown=True, producer_settled=True))
        with store.writer(key) as (_, row):
            original = row['admission_journal_json']
            assert not row['journal']['entries']
            row['journal']['entries'].append(unknown)
            store.save_journal_uncommitted(row)
        try:
            assert _watermark(f)['journal'] == [unknown]
            with patch.object(queue, 'join_available', wraps=queue.join_available) as publication:
                await sweep_sequential(f.org, queue, publish=True)
                assert await discover(f.org, queue, key, generation)
                assert not publication.called and not queue._pending_counts and control() == (0, 2, 2)
        finally:
            with store.writer(key) as (_, row):
                assert row['journal']['entries'] == [unknown]
                row['journal']['entries'].clear()
                store.save_journal_uncommitted(row)
                assert store.row_uncommitted(key)['admission_journal_json'] == original
        print('JOIN producer settled with UNKNOWN, neither publisher', f.mode, flush=True)
        with patch.dict(store._promises, {(identity, sid): (True, False, False)}):
            await sweep_sequential(f.org, queue, publish=True)
            assert not queue._pending_counts
        with patch.dict(store._live, {identity: SimpleNamespace(task=f.db.get_task(key))}):
            await sweep_sequential(f.org, queue, publish=True)
            assert not queue._pending_counts
        with patch.object(queue, '_stopping', True):
            assert await discover(f.org, queue, key, generation)
        assert control() == (0, 2, 2) and not queue._pending_counts
        print('JOIN promise, live identity and stopping queue veto', f.mode, flush=True)
        with patch.object(queue, 'put_nowait', return_value=None) as refused:
            assert await discover(f.org, queue, key, generation)
            refused.assert_called_once_with(slug, key)
        assert control() == (0, 2, 2) and not queue._pending_counts
        assert not queue._admission_reservations and before == _watermark(f)
        print('JOIN stale selection and refused put retained debt', f.mode, flush=True)

        def gated(org: str, task: str, **kwargs: Any) -> bool:
            won = reserve(org, task, **kwargs)
            if task == key:
                admissions.append(won)
                if won:
                    parked()
            return won

        with patch.object(queue, '_reserve_bounded_enqueue', gated):
            winner = asyncio.create_task(sweep_sequential(f.org, queue, publish=True))
            try:
                await asyncio.wait_for(entered.wait(), 15)
                assert queue._admission_reservations == {(slug, key)}
                assert await discover(f.org, queue, key, generation)
                assert admissions == [True, False] and not queue._pending_counts
                assert control() == (0, 2, 2)
            finally:
                release.set()
                await winner
        assert not queue._admission_reservations and control() == (0, 2, 2)
        assert list(queue._queue._queue) == [(slug, key, None)]
        puts = len(f.puts)
        # Existing pending bytes cannot acknowledge an indeterminate owner.
        with patch.object(ordinary_return, 'check_omission', side_effect=sqlite3.OperationalError('cut')) as cut:
            assert await discover(f.org, queue, key, generation)
            assert cut.called and control() == (0, 2, 2)
        # Challenge the coalescing path independently from reservation.
        # The tracked count is real. Its untagged witness is indispensable.
        with patch.dict(queue._pending_deliveries, clear=True):
            assert await discover(f.org, queue, key, generation)
            assert control() == (0, 2, 2) and queue._pending_counts[slug, key] == 1
        assert await discover(f.org, queue, key, generation)
        assert control() == (0, 2, None) and len(f.puts) == puts
        return True

    await _join_resume(f, 0, acknowledged=True, intercept=race)
    assert before == _watermark(f)
    print('JOIN reservation and unreadable proof retained debt, one matching put', f.mode, flush=True)


def _join_comparisons(f: Any, owner: Any, gate: str, check: Any) -> None:
    """Only replace a captured witness, never the current task or charge key."""
    from runtime.orchestrator.launch_refusals import _logical_owner

    captured = owner.join_owner
    roster, proof, payments = captured
    logical = _logical_owner(owner)
    assert f.db._lock._is_owned() and not owner.metadata and owner.event_owner is None
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        result, = peer.execute("SELECT id FROM task_results WHERE task_id=? AND agent=? AND session_id=?",
                               (f.parent, MANAGER, f.previous)).fetchone()
        step, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='orchestration_step' "
                             "AND json_extract(payload,'$.step_number')=?", (f.parent, f.step)).fetchone()
        assert proof[9:13] == (f.step, f.previous, result, step)
        notice, = peer.execute("SELECT notification_id FROM workflow_seq_consumed_notifications "
                               "WHERE initiator_task_id=?", (f.parent,)).fetchone()
        assert proof[13][0][1] == notice
        ids = ([f.trigger] if f.variant in SOLE else f.members if f.scenario == 'recovered-last'
               else [f.children[0], f.next_leg])
        members = proof[14]
        assert [m[0] for m in members] == ids
        for member in members:
            if f.variant in SOLE_STOPS:
                assert member[1:4] == (None, None, f.stop_id)
                assert not peer.execute('SELECT id FROM task_results WHERE task_id=?', (member[0],)).fetchone()
                continue
            assert peer.execute('SELECT t.current_session_id,r.id,t.assigned_agent FROM tasks t JOIN task_results r '
                                'ON t.id=r.task_id AND t.current_session_id=r.session_id AND t.assigned_agent=r.agent '
                                'WHERE t.id=?', (member[0],)).fetchall() == [(member[1], member[2], member[4])]
        assert proof[17] == owner.task.active_fanout
    writes = f.conn.total_changes
    for label, index, other in (
        ('bridge', 1, None), ('result', 11, result - 1), ('step', 12, step - 1),
        ('spend', 13, ()), ('member', 14, members[:-1]), ('origin', 16, (-1,) if f.variant in SOLE else ()),
        ('generation', 18, -1),
    ):
        assert proof[index] != other
        altered = (*proof[:index], other, *proof[index + 1:])
        prior = len(f.mail_reads)
        with patch.object(owner, 'join_owner', (roster, altered, payments)):
            assert _logical_owner(owner) == logical and not check(), (label, gate)
            assert owner.join_owner == (roster, altered, payments)
        assert len(f.mail_reads) > prior and f.mail_reads[-1] == ('clear', False)
    if f.variant in SOLE:
        # Change only the current policy witness, preserving the same
        # resolved names, task fingerprint, member and charge history.
        pair = f.db.get_reviewer_agents_pair()
        changed = pair | {'reviewer_agents': pair.get('reviewer_agents', '[]') + ' '}
        with patch.object(f.db, 'get_reviewer_agents_pair', return_value=changed) as read:
            assert _logical_owner(owner) == logical and not check() and read.called
            assert owner.join_owner is captured
    # A second purpose and a replacement purpose must both lose. Use the
    # event observed on the earlier real turn, without adding unread mail.
    with patch.object(owner, 'event_owner', (proof[1], roster, (f.previous, f.step, result, None, (notice,)))):
        assert _logical_owner(owner) == logical and not check()
    if f.variant == 'sole-refused' and not f.prior:
        earlier = next(item.event_owner for item in f.commits
                       if item.task.id == f.parent and item.event_owner and item.event_owner[2][4])
        assert notice in earlier[2][4] and not _unread(f)
        reads = len(f.mail_reads)
        with patch.object(owner, 'join_owner', None), patch.object(owner, 'event_owner', earlier):
            assert _logical_owner(owner) == logical and not check()
            assert owner.join_owner is None and owner.event_owner is earlier
        assert len(f.mail_reads) > reads and f.mail_reads[-1] == ('clear', False)
        print('PURPOSE exclusive earlier event rejected on spent join', gate, f.mode, flush=True)
    assert f.conn.total_changes == writes and owner.join_owner is captured
    # A storable contradictory verdict must be rejected by a fresh
    # membership read. Roll back the single challenged cell, including
    # when called from the outer writer transaction.
    last = members[-1]
    f.conn.execute('SAVEPOINT join_verdict').close()
    try:
        if f.variant in SOLE_STOPS:
            update = ("UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) "
                      "WHERE id=? AND task_id=? AND action='task_cancelled'", (last[3], last[0]))
        else:
            verdict = 'APPROVE' if f.variant == 'sole-mismatch' else 'REQUEST_CHANGES'
            update = ('UPDATE task_results SET verdict=? WHERE id=? AND task_id=? AND verdict IS NOT ?',
                      (verdict, last[2], last[0], verdict))
        with closing(f.conn.execute(*update)) as cur:
            assert cur.rowcount == 1
        reached = len(f.mail_reads)
        assert _logical_owner(owner) == logical and not check() and len(f.mail_reads) > reached
        assert owner.join_owner is captured
    finally:
        f.conn.execute('ROLLBACK TO join_verdict').close()
        f.conn.execute('RELEASE join_verdict').close()
    print('JOIN same-key predicate vetoes', gate, f.mode, result, step, ids, flush=True)


async def _unknown_join(f: Any) -> None:
    from runtime.orchestrator.task_pause import discover_root_pause_work

    task = f.db.get_task(f.parent)
    assert (task.status, task.block_kind, task.current_session_id, task.orchestration_step_count) == (
        'in_progress', 'delegated', f.previous, 4 if f.variant in HISTORY or f.prior else 3)
    before = _watermark(f), _attempts(f)
    entry, = before[0]['journal']
    assert entry['phase'] == 'unknown' and entry['context']['execution_unknown']
    assert entry['task_id'] == f.parent and entry['started_at'] is None
    if f.phase == 'reopen':
        assert not f.queue._native_work and not f.org._native_task_users
        assert not f.org.orchestrator._team_moves._reservations
    release = 4 if f.variant == 'direct-third' else 2
    if f.gate in ('late-debit', 'late-failure'):
        assert f.phase == 'reopen'
        with closing(_reader(f)) as peer:
            assert peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                'WHERE root_task_id=?', (f.parent,)).fetchone() == (0, 0, None)
            assert peer.execute("SELECT count(*) FROM audit_log WHERE task_id=? AND "
                                "action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'",
                                (f.parent,)).fetchone() == (int(f.gate == 'late-failure'),)
        assert before == (_watermark(f), _attempts(f)) and not f.queue._pending_counts
        print('CUSTODY retained unclosed preparation without a new charge', f.mode, flush=True)
        print('JOIN unclosed preparation retained', f.mode, entry['id'], flush=True)
        return
    await sweep_sequential(f.org, f.queue, publish=True)
    await discover_root_pause_work(f.org, f.queue, f.parent, release)
    with closing(_reader(f)) as peer:
        assert peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                            'WHERE root_task_id=?', (f.parent,)).fetchone() == (0, release, release)
    assert before == (_watermark(f), _attempts(f)) and not f.queue._pending_counts
    print('JOIN unclosed preparation retained', f.mode, entry['id'], flush=True)


async def _taken_join(f: Any) -> None:
    """The actual paid worker is submitted, but has not selected a purpose."""
    from runtime.orchestrator import task_pause

    if f.variant == 'paid-replacement':
        from runtime.infrastructure.task_pause_controls import JournalCapacity
        store = f.db._task_pause_store
        price = store.price_uncommitted
        errors = []

        def control():
            with closing(_reader(f)) as peer:
                return peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                    'WHERE root_task_id=?', (f.parent,)).fetchone()

        def receipts():
            with closing(_reader(f)) as peer:
                return [json.loads(row[0]) for row in peer.execute(
                    "SELECT payload FROM audit_log WHERE task_id=? AND action='task_native_launch_boundary' "
                    "AND json_extract(payload,'$.kind')='refused' ORDER BY id", (f.parent,))]

        def denied(row, **kwargs):
            if row['journal']['entries']:
                entry, = row['journal']['entries']
                assert entry['task_id'] == f.parent and not errors
                errors.append(JournalCapacity())
                raise errors[0]
            return price(row, **kwargs)

        with patch.object(store, 'price_uncommitted', denied):
            await _paid_reuse(f, control, receipts)
        first, second = receipts()
        assert len(errors) == 1 and errors[0].retired
        assert first['count'] == 1 and second['count'] == 2 and first['attempt_id'] != second['attempt_id']
        assert first['logical_owner'] == second['logical_owner'] and first['first_cause'] == second['first_cause']
        await _advance(f, 'done')
        f.winning_batch = f.batch.call_args
        assert f.puts == f.takes == [f.parent, f.parent] and len(f.inputs) == 1
        return

    eligible = task_pause.eligible
    reached, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    owners = []

    def gated(orch, task, **kwargs):
        if task.id == f.parent and kwargs.get('invocation') and not owners:
            assert not f.db._lock._is_owned() and not orch._team_moves.gate._is_owned()
            owner = kwargs['invocation']
            assert not owner.journal_entered and owner.join_owner is None
            owners.append(owner)
            loop.call_soon_threadsafe(reached.set)
            assert release.wait(30)
        return eligible(orch, task, **kwargs)

    with patch.object(task_pause, 'eligible', gated):
        worker = asyncio.create_task(_advance(f, 'done'))
        try:
            await asyncio.wait_for(reached.wait(), 20)
            work, = f.queue._native_work
            assert work.attachment is f.org and work in f.org._native_task_users
            assert work.item == ('scratch', f.parent, None) and not f.queue._pending_counts
            await f.startup.aclose()
            assert f.puts == [f.parent] * (1 if f.scenario == 'recovered-then' else 2)
            assert f.takes == [f.parent]
        finally:
            release.set()
            await worker
    assert owners == f.commits and len(owners[0].join_owner[2]) == 1
    f.winning_batch = f.batch.call_args
    if f.scenario == 'recovered-then':
        assert f.puts == f.takes == [f.parent] and not f.deliveries
        _idle(f)
        return
    before = _watermark(f), _attempts(f)
    f.permits.release()
    await _worker_returned(f)
    _no_entry(f, *before)
    assert f.puts == f.takes and not f.deliveries
    _idle(f)
    print('JOIN late original retired, paid take won', f.mode, flush=True)


async def _competing_joins(f: Any) -> None:
    """Two independent publishers, one conditional failure, no extra debit."""
    from runtime.infrastructure.task_pause_controls import JournalCapacity
    from runtime.orchestrator import launch_refusals
    from runtime.orchestrator.task_pause import TaskInvocation, discover_root_pause_work

    key, queue = f.parent, f.queue
    store, moves = f.db._task_pause_store, f.org.orchestrator._team_moves
    rival = f.loss == 'join-rival'
    before = _watermark(f)

    def charges():
        with closing(_reader(f)) as peer:
            return [json.loads(row[0]) for row in peer.execute("SELECT payload FROM audit_log WHERE task_id=? "
                "AND action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused' "
                "ORDER BY id", (key,))]

    def control():
        with closing(_reader(f)) as peer:
            return peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                'WHERE root_task_id=?', (key,)).fetchone()

    prior = charges()
    assert [r['count'] for r in prior] == ([1, 2] if rival else [1, 2, 3])
    assert control() == (1, 1, None) and not f.puts and not f.inputs
    assert store.control(key, held=False, expected_generation=1, actor='founder', sessions=f.org.sessions)
    assert control() == (0, 2, 2) and await discover_root_pause_work(f.org, queue, key, 2)
    assert control() == (0, 2, None) and list(queue._queue._queue) == [('scratch', key, None)]
    assert f.puts == [key] and not f.takes and not f.child_wake.called
    loop = asyncio.get_running_loop()
    ready, release = asyncio.Event(), threading.Event()
    third, finish = asyncio.Event(), threading.Event()
    check = launch_refusals.check_allowance
    settle = launch_refusals.settle_refusal
    fail, tail = run_step._fail, run_step._fail_terminal_tail
    price = store.price_uncommitted
    seen, spent, prices, payments, results, tails = [], [], [], [], [], []

    def hold(entered, gate):
        assert not f.db._lock._is_owned() and not moves.gate._is_owned()
        loop.call_soon_threadsafe(entered.set)
        assert gate.wait(30)

    def allowance(owner):
        assert f.db._lock._is_owned() and f.conn.in_transaction and not owner.journal_entered
        assert owner.task.id == key and owner.admission_generation == (key, 2)
        assert len(owner.join_owner[2]) == len(prior)
        seen.append(owner)
        try:
            check(owner)
        except launch_refusals.AdmissionSpent as exc:
            assert not rival and exc.payload == prior[-1]
            spent.append(owner)
            raise
        assert rival

    def denied(row, **kwargs):
        entries = row['journal']['entries']
        if entries:
            entry, = entries
            assert rival and entry['id'] == seen[-1].identity and charges() == prior
            prices.append(entry['id'])
            raise JournalCapacity
        return price(row, **kwargs)

    def debit(owner, error, **kwargs):
        assert rival and not kwargs['prepared'] and not owner.reserve_entered
        assert not f.conn.in_transaction and not _watermark(f)['journal']
        payments.append(error)
        if owner is seen[0]:
            hold(ready, release)
            assert len(charges()) == 3
        won = settle(owner, error, **kwargs)
        assert (owner is seen[1]) == won == error.retired
        return won

    def race(*args, **kwargs):
        assert len(charges()) == 3
        if rival:
            hold(third, finish)
        elif len(spent) == 1:
            hold(ready, release)
        answer = fail(*args, **kwargs)
        results.append(answer)
        return answer

    def finished(*args, **kwargs):
        assert not f.db._lock._is_owned()
        tails.append(args[1])
        return tail(*args, **kwargs)

    with ExitStack() as cuts:
        cuts.enter_context(patch.object(launch_refusals, 'check_allowance', allowance))
        cuts.enter_context(patch.object(launch_refusals, 'settle_refusal', debit))
        cuts.enter_context(patch.object(run_step, '_fail', race))
        cuts.enter_context(patch.object(run_step, '_fail_terminal_tail', finished))
        cuts.enter_context(patch.object(store, 'price_uncommitted', denied))
        stage = cuts.enter_context(patch.object(TaskInvocation, '_price_admission', autospec=True,
                                                side_effect=TaskInvocation._price_admission))
        save = cuts.enter_context(patch.object(store, 'save_journal_uncommitted', wraps=store.save_journal_uncommitted))
        reserve = cuts.enter_context(patch.object(moves, 'reserve_task_uncommitted', wraps=moves.reserve_task_uncommitted))
        f.permits.release()
        try:
            await asyncio.wait_for(ready.wait(), 20)
            assert f.takes == [key] and not queue._pending_counts and charges() == prior
            first, = queue._native_work
            assert first.item == ('scratch', key, None) and first in f.org._native_task_users
            await f.startup.aclose()
            assert f.puts == [key, key] and f.takes == [key] and not f.inputs
            f.permits.release()
            if rival:
                await asyncio.wait_for(third.wait(), 20)
                assert len(queue._native_work) == 2 and not tails and not results
                release.set()
                await _worker_returned(f)
                f.retained_failure = first
                error, = first.failures
                assert error is payments[0] is first.run.exception() and isinstance(error, JournalCapacity)
                assert not error.retired and error.capacity_owner is seen[0]
                assert first in queue._native_work and first in f.org._native_task_users
                assert not tails and not results
            else:
                await _worker_returned(f)
                assert results == [True] and tails == [key] and queue._native_work == {first}
        finally:
            release.set()
            finish.set()
        await _worker_returned(f)
        await asyncio.wait_for(queue._queue.join(), 5)
        assert len(seen) == 2 and seen[0].identity != seen[1].identity
        assert not reserve.called and not save.called and not moves._reservations and not store._promises
        assert not store._live and not _watermark(f)['journal']
        assert all(not o.launch_observed and not o.reserve_entered and not o.prepare_complete for o in seen)
        assert tails == [key] and f.puts == f.takes and not queue._pending_counts
        if rival:
            assert results == [True] and prices == [o.identity for o in seen] and stage.call_count == 2
            assert not spent and len(payments) == 2 and payments[1].retired
            assert queue._native_work == {first} and charges()[-1]['invocation_id'] == seen[1].identity
        else:
            _idle(f)
            assert results == [True, False] and spent == seen and not prices and not stage.called
            assert all(not o.journal_entered for o in seen)
    rows = charges()
    assert len(rows) == 3 and rows[:len(prior)] == prior and rows[-1]['count'] == 3
    assert all(r['first_cause'] == rows[0]['first_cause'] for r in rows)
    assert len({r['logical_owner'] for r in rows}) == 1
    failed = f.db.get_task(key)
    assert failed.status == 'failed' and failed.completed_at and failed.active_fanout is failed.active_chain is None
    assert failed.note.startswith('launch_refused: bounded_admission; attempts=3; first_stage=native_admission;')
    assert not any(e['action'] == 'fanout_join' for e in f.db.get_audit_logs(key))
    assert not f.entries and not f.inputs and not f.commits and not f.claims
    after = _watermark(f)
    assert all(before[k] == after[k] for k in before if k != 'tasks')
    print('SPENT two real takes', f.mode, results, 'prices', len(prices), 'charges', len(rows), flush=True)


async def _refusals(f, key):
    from runtime.infrastructure.task_pause_controls import JournalCapacity
    from runtime.orchestrator import launch_refusals
    from runtime.orchestrator.orchestrator import WorkspaceNotInitialized

    manager = key == f.parent
    join = f.loss.startswith('join-')
    untagged = join or f.scenario in (*UNTAGGED_REFUSALS, LATE_EVENT)
    refusal = f.loss if join else f.scenario
    prepared = refusal.endswith('-prepared') or refusal == 'join-unknown'
    mixed = refusal.endswith('-mixed')
    limit = 1 if prepared else 2 if mixed else 3
    before = _watermark(f)
    attempts = []
    settle = launch_refusals.settle_refusal
    orch = f.org.orchestrator
    store = f.db._task_pause_store

    current = launch_refusals._current
    gates = []
    tails = []
    active = []
    terminal = run_step._fail_terminal_tail

    @contextmanager
    def view(invocation):
        assert not f.db._lock._is_owned() and not active
        with manager_view(invocation) as evidence:
            assert evidence is not None
            active.append(evidence)
            try:
                yield evidence
            finally:
                active.pop()

    def checked(owner, **kwargs):
        if untagged and not active:
            # On the rejected version the DB gate never takes the roster.
            assert f.db._lock._is_owned() and kwargs['manager'] is None
            return current(owner, **kwargs)
        assert f.db._lock._is_owned() and active == [kwargs['manager']]
        count, = f.conn.execute("SELECT count(*) FROM audit_log WHERE task_id=? AND "
            "action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'", (key,)).fetchone()
        gate = 'failure' if count == limit else 'debit'
        if f.scenario in LOST_EVENTS:
            assert gate == 'debit' and control() == (1, 1, None) and not current(owner, **kwargs)
            gates.append('lost-before')
            return False
        if paused and control()[0]:
            assert gate == 'failure' and not current(owner, **kwargs)
            gates.append('lost-held')
            return False
        gates.append(gate)
        # Use the same invocation, lock and winner predicate as the actual
        # debit and failure writers. Roll back only private competing facts.
        for fault, sql, args in (
            ('held', 'UPDATE task_pause_controls SET held=1,generation=generation+1 WHERE root_task_id=?', (key,)),
            ('stale', 'UPDATE tasks SET orchestration_step_count=orchestration_step_count+1 WHERE id=?', (key,)),
            ('revision', 'UPDATE tasks SET revision_count=revision_count+1 WHERE id=?', (key,)),
            ('changed', "UPDATE tasks SET assigned_agent='other' WHERE id=?", (key,)),
            ('cancelled', 'UPDATE tasks SET cancelled_at=created_at WHERE id=?', (key,)),
            ('callback', 'INSERT INTO task_results(task_id,agent,session_id,created_at) '
                         'SELECT id,assigned_agent,?,created_at FROM tasks WHERE id=?', (owner.session_id, key)),
        ):
            f.conn.execute('SAVEPOINT refusal_loser').close()
            try:
                with closing(f.conn.execute(sql, args)) as cursor:
                    assert cursor.rowcount == 1
                writes = f.conn.total_changes
                assert not current(owner, **kwargs), (gate, fault)
                assert f.conn.total_changes == writes
            finally:
                f.conn.execute('ROLLBACK TO refusal_loser').close()
                f.conn.execute('RELEASE refusal_loser').close()
        agent, revision = active[0]
        wrong = ('0' if revision[0] != '0' else '1') + revision[1:]
        assert not current(owner, **dict(kwargs, manager=(agent, wrong)))
        print('REFUSAL losers', f.scenario, gate, count, 'held stale changed cancelled callback roster', flush=True)
        if join:
            assert owner.event_owner is None and 'ordinary_return' not in owner.metadata
            captured = owner.join_owner
            assert captured and captured[0] == bytes.fromhex(revision)
            if hasattr(f, 'challenge_refusal') and gate not in f.challenges:
                f.challenge_refusal(owner, gate, active[0], lambda: current(owner, **kwargs))
            if refusal == 'join-prepared' and f.variant not in TERMINAL_CASES or refusal == 'join-sweep' and not count:
                _join_comparisons(f, owner, gate, lambda: current(owner, **kwargs))
            with patch.object(owner, 'join_owner', (captured[0], (), captured[2])):
                assert not current(owner, **kwargs)
            with patch.object(f, 'deciding_refusal', gate, create=True):
                won = current(owner, **kwargs)
            assert won and not _unread(f) and owner.join_owner is captured
            if f.gate == 'late-' + gate:
                assert f.db._lock._is_owned() and active and not f.queue._stopping
                assert f.custody_reads[-1] == gate and count == int(gate == 'failure')
                if f.prior in PRIOR_FEEDBACK:
                    f.retain_producer(owner)
                else:
                    f.queue.close_admission()
                    print('CUSTODY stopped after clean refusal check', gate, count, flush=True)
            print('PURPOSE no mail', f.mode, gate, count, flush=True)
            return won
        prior = len(getattr(f, 'mail_reads', ()))
        if untagged:
            captured = len(f.event_reads)
        won = current(owner, **kwargs)
        if untagged:
            witness = owner.event_owner
            assert witness[2] == f.purpose, (witness[2], f.purpose)
            assert f.event_reads[captured:] == [(f.purpose, False)], (gate, f.event_reads[captured:])
            if f.scenario == JOIN_EVENT:
                assert witness[2][5] and witness[2][7] == tuple(f.children)
                assert not witness[2][3] and witness[2][4]
                logical = launch_refusals._logical_owner(owner)
                # Only the captured purpose changes. The real unread page
                # remains visible to the decision, and never becomes a Join.
                replacement = f.spent_join
                assert replacement[0] == witness[1] and replacement[1][1] is witness[0]
                assert replacement[1][14] and not replacement[2]
                prior = len(f.mail_reads)
                with patch.object(owner, 'event_owner', None), patch.object(owner, 'join_owner', replacement):
                    assert launch_refusals._logical_owner(owner) == logical and not current(owner, **kwargs)
                    assert owner.event_owner is None and owner.join_owner is replacement
                assert len(f.mail_reads) > prior and f.mail_reads[-1] == ('mail', False)
                assert owner.event_owner is witness and not owner.join_owner and current(owner, **kwargs)
                print('PURPOSE exclusive Join rejected on unread event', gate, f.mode, flush=True)
            if f.scenario == LATE_EVENT:
                assert witness[2][3] and witness[2][4] == (f.second_notice,)
            assert won and len(f.mail_reads) > prior, (gate, won, prior, len(f.mail_reads))
            from runtime.orchestrator.task_pause import fingerprint
            identity = fingerprint(owner.task)
            assert fingerprint(f.db.get_task(key)) == identity
            # Keep a healthy current event. Substitute only the evidence from
            # the earlier read. This cannot change either fingerprint or key.
            for i, wrong in ((0, 'other'), (1, -1), (2, -1), (3, None if witness[2][3] else -1),
                             (3, 'other'), (4, () if witness[2][4] else ('supplanted',)),
                             (4, ('missing',)), (5, 'changed'), (6, 'changed'), (7, ('other',))):
                altered = list(witness[2])
                altered[i] = wrong
                reads = len(f.mail_reads)
                with patch.object(owner, 'event_owner', (*witness[:2], tuple(altered))):
                    assert not current(owner, **kwargs), (gate, i)
                    assert len(f.mail_reads) > reads and fingerprint(owner.task) == identity
            with patch.dict(owner.metadata, ordinary_return={}):
                assert not current(owner, **kwargs)
            with patch.dict(store._live, rival=SimpleNamespace(task=owner.task)):
                assert not current(owner, **kwargs)
            if owner.prepare_complete:
                entry, = _watermark(f)['journal']
                assert (entry['id'], entry['session_id'], entry['fingerprint'], entry['started_at']) == (
                    owner.identity, owner.session_id, identity, None)
                assert orch._team_moves._reservations[owner.identity] is owner.move_reservation
                assert store._live[owner.identity] is owner
            assert owner.event_owner == witness
            assert f.mail_reads[-1] == ('mail' if f.step == 1 or f.scenario == JOIN_EVENT else 'control', False)
            # A prior control receipt can coexist with an unread second page.
            print('PURPOSE winner', f.scenario, gate, 'unread' if f.purpose[4] else 'drained',
                  'receipt', bool(f.purpose[3]), 'fast query', f.event_reads[captured][1], flush=True)
        return won

    def tail(*args, **kwargs):
        assert not active and not f.db._lock._is_owned()
        tails.append(args[1])
        return terminal(*args, **kwargs)

    from runtime.orchestrator.task_pause import TaskInvocation
    manager_view = TaskInvocation._manager_view

    paid, release_paid = asyncio.Event(), threading.Event()
    readbacks = []
    capacity_errors = []
    execute = f.db.execute

    def deny_readback(sql, parameters=()):
        if (readbacks or parameters != (key, 'task_native_launch_boundary')
                or not sql.startswith('SELECT payload FROM audit_log ') or not sql.endswith('LIMIT 1')):
            return execute(sql, parameters)
        assert f.db._lock._is_owned() and not f.conn.in_transaction
        committed, = receipts()

        def deny(action, table, column, schema, trigger):
            if action == sqlite3.SQLITE_READ and table == 'audit_log' and column == 'payload':
                readbacks.append(committed)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        f.conn.set_authorizer(deny)
        try:
            return execute(sql, parameters)
        finally:
            f.conn.set_authorizer(None)
            assert execute(sql, parameters).fetchone()[0] == committed

    def account(owner, error, **kwargs):
        attempts.append(owner)
        if join and not prepared:
            capacity_errors.append(error)
        assert owner.task.id == key and not owner.admitted and not owner.launch_observed
        assert owner.prepare_complete == kwargs['prepared'] == prepared
        if f.scenario in LOST_EVENTS:
            assert not active and not f.db._lock._is_owned() and not f.conn.in_transaction
            assert owner.event_owner[2] == f.purpose and not receipts()
            assert store.control(key, held=True, expected_generation=0, actor='founder', sessions=f.org.sessions)
        result = settle(owner, error, **kwargs)
        if f.scenario in LOST_EVENTS:
            assert not result and not error.retired and not receipts()
        elif not prepared and len(attempts) == 1:
            assert not result and not settle(owner, error, **kwargs)
            if refusal == 'join-sweep' and error.retired:
                assert not active and not f.db._lock._is_owned() and not orch._team_moves.gate._is_owned()
                loop.call_soon_threadsafe(paid.set)
                assert release_paid.wait(30)
        return result

    from runtime.orchestrator.task_pause import discover_root_pause_work
    historical = f.scenario == HISTORICAL
    paused = (historical or f.scenario in PAUSED_REFUSALS or refusal.endswith('-paused')
              or refusal == 'join-double' or refusal == 'join-unknown' and not f.gate)
    # After the child's third debit, failure lost to Pause. Release is still pending
    # when the parent encounters its own, independent first refusal.
    generation = 2 if f.variant == 'direct-third' else 0
    fail = run_step._fail
    price = store.price_uncommitted
    prices = []

    def control() -> tuple:
        with closing(_reader(f)) as peer:
            return peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                'WHERE root_task_id=?', (f.parent,)).fetchone()

    def receipts() -> list[str]:
        with closing(_reader(f)) as peer:
            return [r[0] for r in peer.execute("SELECT payload FROM audit_log WHERE task_id=? "
                "AND action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused' "
                "ORDER BY id", (key,))]

    if f.variant == 'direct-third':
        assert manager and control() == (0, 2, 2) and not receipts()

    def third(*args, **kwargs):
        assert not f.db._lock._is_owned() and args[1] == key
        assert [json.loads(r)['count'] for r in receipts()] == list(range(1, limit + 1))
        assert not active and control() == (0, generation, generation or None)
        if f.scenario == 'control-cancel':
            prior = receipts()
            with closing(sqlite3.connect(f.db_path, timeout=0)) as peer, peer:
                assert peer.execute('PRAGMA journal_mode').fetchone() == ('wal',)
                stamp = datetime.now(timezone.utc).isoformat()
                assert peer.execute("UPDATE tasks SET status='cancelled',cancelled_at=?,updated_at=?,block_kind=NULL "
                                    "WHERE id=? AND status='in_progress' AND cancelled_at IS NULL",
                                    (stamp, stamp, key)).rowcount == 1
            assert not fail(*args, **kwargs) and receipts() == prior
            gates.append('lost-after')
            return False
        if f.scenario == RIVAL:
            prior = receipts()
            release_b.set()
            assert b_finished.wait(15) and receipts() == prior
            assert not tails and control() == (0, 0, None)
            return fail(*args, **kwargs)
        assert store.control(f.parent, held=True, expected_generation=generation, actor='founder', sessions=f.org.sessions)
        assert control() == (1, generation + 1, None)
        assert not fail(*args, **kwargs)
        return False

    def price_only_admission(row, **kwargs):
        entries = row['journal']['entries']
        if entries and entries[-1]['task_id'] == key and entries[-1]['phase'] == 'prepared':
            prices.append(entries[-1]['id'])
            if refusal == 'join-debt':
                f.rolled_back = dict(entries[-1])
            raise JournalCapacity
        return price(row, **kwargs)

    native = f.queue._submit
    owned = []

    def submitted(dispatcher, item):
        work = native(dispatcher, item)
        assert work is not None and work in f.org._native_task_users and work in f.queue._native_work
        owned.append(work)
        return work

    def retired():
        for work in owned:
            assert work.item[:2] == ('scratch', key) and work.attachment is f.org
            assert not work.failures and work.run.done() and work.run.exception() is None
            # Only seq_visit receives a second worker_finished token.
            assert work.preparation.done() and work.preparation.result() is work.owner is None
            assert work.retirement is None and work.task.done() and work.task.exception() is None
            assert work not in f.org._native_task_users and work not in f.queue._native_work

    loop = asyncio.get_running_loop()
    b_priced, release_b, b_finished = asyncio.Event(), threading.Event(), threading.Event()
    competitor = []

    def competing(owner, exc, **kwargs):
        if not competitor:
            assert not f.db._lock._is_owned() and not f.conn.in_transaction
            assert len(receipts()) == 2 and not kwargs['prepared']
            competitor.append(owner)
            loop.call_soon_threadsafe(b_priced.set)
            assert release_b.wait(20)
            assert len(receipts()) == 3
            with f.db._lock:
                assert current(owner, refusal=True)
            history = launch_refusals._history

            def debit(invocation, logical):
                assert invocation is owner
                _writer_suffix(f, owner, logical, history, 'rival')
                return history(owner, logical)

            with patch.object(launch_refusals, '_history', debit):
                assert not settle(owner, exc, **kwargs) and not exc.retired
            return False
        return account(owner, exc, **kwargs)

    def price_loser(metadata):
        try:
            orch.run_step(key, metadata)
        except JournalCapacity as exc:
            assert exc.capacity_owner is competitor[0] and not exc.retired
            assert not competitor[0].reserve_entered and not competitor[0].prepare_complete
            assert competitor[0].identity not in store._live and not _watermark(f)['journal']
            print('SPENT rival price only, propagated without debit or retirement', flush=True)
        else:
            raise AssertionError('rival borrowed debit')
        finally:
            b_finished.set()

    ranges = []
    for n in range(1, limit + 1):
        if mixed and n == limit:
            prepared = True
        assert [item[1] for item in f.queue._queue._queue] == [key]
        if untagged:
            (slug, key_taken, metadata), = f.queue._queue._queue
            assert (slug, key_taken) == ('scratch', key) and 'ordinary_return' not in (metadata or {})
            assert f.queue.untagged_pending(slug, key)
        elif manager:
            assert _queued_return(f).repair == (n > 1)
        with ExitStack() as faults:
            rival = f.scenario == RIVAL and n == 3
            if join:
                from runtime.orchestrator import ordinary_return
                omission = ordinary_return.check_omission

                def observe(*args, **kwargs):
                    try:
                        return omission(*args, **kwargs)
                    except Exception as exc:
                        if kwargs.get('dependencies'):
                            import traceback
                            site = traceback.extract_tb(exc.__traceback__)[-3:]
                            print('JOIN evidence veto', type(exc).__name__, getattr(exc, 'code', None),
                                  [(s.name, s.lineno) for s in site], flush=True)
                        raise

                faults.enter_context(patch.object(ordinary_return, 'check_omission', observe))
            if f.phase == 'intact' and (f.scenario in ('refused-child', 'manager-capacity')
                                        or refusal == 'join-capacity'):
                _observe_refusal_range(faults, f, key, ranges)
            if refusal == 'join-readback':
                faults.enter_context(patch.object(f.db, 'execute', deny_readback))
            faults.enter_context(patch.object(f.queue, '_submit', submitted))
            faults.enter_context(patch.object(launch_refusals, 'settle_refusal', competing if rival else account))
            if prepared:
                faults.enter_context(patch.object(orch, '_readiness_marker', return_value=f.root / 'absent-marker'))
            else:
                faults.enter_context(patch.object(store, 'price_uncommitted', price_only_admission))
            if (paused or rival or f.scenario == 'control-cancel') and n == limit:
                faults.enter_context(patch.object(run_step, '_fail', third))
                faults.enter_context(patch.object(run_step, '_fail_terminal_tail', tail))
            if rival:
                item, = f.queue._queue._queue
                f.drop = True
                f.permits.release()
                assert await asyncio.wait_for(f.retired.get(), 20) == key
                assert f.dropped == (('scratch', key), {}, 0, 0, 0)
                b = asyncio.create_task(asyncio.to_thread(price_loser, item[2]))
                try:
                    await asyncio.wait_for(b_priced.wait(), 15)
                    await _periodic(f)
                    assert [v[1] for v in f.queue._queue._queue] == [key]
                    await _without_callback(f, key)
                finally:
                    release_b.set()
                    await b
                assert tails == [key] and len(competitor) == 1
                assert prices == [o.identity for o in (*attempts[:2], competitor[0], attempts[2])]
                assert len(set(prices)) == 4 and len(owned) == 3
            elif manager:
                # Preserve actual metadata. Direct calls contain propagated
                # losers separately from the queue's native close barrier.
                if not untagged:
                    metadata = dict(ordinary_return=_queued_return(f))
                faults.enter_context(patch.object(TaskInvocation, '_manager_view', view))
                faults.enter_context(patch.object(launch_refusals, '_current', checked))
                faults.enter_context(patch.object(run_step, '_fail_terminal_tail', tail))
                if f.scenario in LOST_EVENTS:
                    if f.scenario == 'unread-barrier':
                        f.permits.release()
                        await _worker_returned(f)
                        await asyncio.wait_for(f.queue._queue.join(), 5)
                        work, = owned
                        assert work in f.queue._native_work and work in f.org._native_task_users
                        error, = work.failures
                        assert isinstance(error, JournalCapacity) and error.capacity_owner is attempts[0]
                        assert work.run.done() and work.run.exception() is error and work.task.done()
                        f.retained_failure = work
                    else:
                        await _advance(f, 'drop', drop=True)
                        try:
                            await asyncio.to_thread(orch.run_step, key, metadata)
                        except JournalCapacity as exc:
                            assert not exc.retired and exc.capacity_owner is attempts[0]
                        else:
                            raise AssertionError('unaccounted error swallowed')
                        assert not owned
                    assert not receipts() and not tails and gates == ['lost-before']
                    assert _watermark(f) == before and not store._live and not orch._team_moves._reservations
                    print('REFUSAL before debit lost', f.scenario, 'no retirement credit', flush=True)
                    return
                if join:
                    before_entries = len(f.entries)
                    reused = f.variant == 'paid-reuse' and n == 2
                    if reused:
                        await _paid_reuse(f, control, receipts)
                    else:
                        f.permits.release()
                    if refusal == 'join-sweep':
                        # If the owner failed before readback, let its actual
                        # failure reach the observer instead of timing out.
                        returned = asyncio.create_task(_worker_returned(f))
                        waiting = asyncio.create_task(paid.wait())
                        try:
                            done, _ = await asyncio.wait((returned, waiting), timeout=25,
                                                         return_when=asyncio.FIRST_COMPLETED)
                            assert done
                            if waiting in done:
                                work, = owned
                                assert work in f.queue._native_work and work in f.org._native_task_users
                                assert work.attachment is f.org and not work.run.done() and not work.task.done()
                                assert not f.queue._pending_counts and not f.queue._queue.qsize()
                                assert capacity_errors[0].retired and gates == ['debit', 'debit']
                                prior = receipts()
                                assert len(prior) == 1 and json.loads(prior[0])['invocation_id'] == attempts[0].identity
                                initial = _attempts(f)
                                available = f.queue.join_available
                                charges = []

                                def live(org, task, budget, *, reserved):
                                    assert org is f.org and task == key and reserved
                                    assert not f.queue._admission_lock._is_owned()
                                    before_work = budget.traversed
                                    answer = available(org, task, budget, reserved=reserved)
                                    charges.append(budget.traversed - before_work)
                                    assert not answer and len(f.queue._native_work) == len(org._native_task_users) == 1
                                    # Validate the finite precheck with the same live registrations.
                                    exhausted = _ReadBudget()
                                    exhausted.traversed = exhausted.traversal_limit - 1
                                    assert not available(org, task, exhausted, reserved=reserved)
                                    assert exhausted.traversed == exhausted.traversal_limit - 1
                                    return answer

                                with patch.object(f.queue, 'join_available', live):
                                    await sweep_sequential(f.org, f.queue, publish=True)
                                assert charges == [2]
                                assert _attempts(f) == initial and receipts() == prior and _watermark(f) == before
                                assert work in f.queue._native_work and work in f.org._native_task_users
                                print('REFUSAL live paid worker veto', f.mode, flush=True)
                        finally:
                            release_paid.set()
                            waiting.cancel()
                            await asyncio.gather(waiting, return_exceptions=True)
                            await returned
                    elif not reused:
                        await _worker_returned(f)
                    if not reused:
                        await asyncio.wait_for(f.queue._queue.join(), 5)
                    work = owned[-1]
                    assert work.item == ('scratch', key, None) and work.attachment is f.org
                    assert len(f.entries) == before_entries and len(attempts) == n
                    if work.failures:
                        f.retained_failure = work
                        error, = work.failures
                        assert work in f.queue._native_work and work in f.org._native_task_users
                        assert work.run.done() and work.run.exception() is error and work.task.done()
                        if f.gate in ('late-debit', 'late-failure'):
                            assert isinstance(error, WorkspaceNotInitialized) and control() == (0, 0, None)
                            assert f.queue._stopping == (f.prior not in PRIOR_FEEDBACK)
                            assert not tails and f.puts == f.takes
                            assert gates == (['debit', 'failure'] if f.gate == 'late-failure' else ['debit'])
                            owner, = attempts
                            assert owner.prepare_complete and owner.return_reason == 'producer' and not owner.admitted
                            assert not owner.launch_observed and not store._live
                            assert orch._team_moves._reservations[owner.identity].cleanup_failed
                            after = _watermark(f)
                            assert all(after[k] == before[k] for k in before if k != 'journal')
                            entry, = after['journal']
                            assert entry['phase'] == 'unknown' and entry['id'] == owner.identity
                            if f.gate == 'late-debit':
                                assert not receipts()
                            else:
                                charge, = map(json.loads, receipts())
                                assert charge['count'] == 1 and charge['disposition'] == 'unclosed_preparation'
                                assert (charge['invocation_id'], charge['attempt_id'], charge['session_id']) == (
                                    owner.identity, owner.refusal_attempt_id, owner.session_id)
                            print('CUSTODY no failure or tail, preserved debits', f.mode, len(receipts()), flush=True)
                            print('JOIN unclosed preparation retained', f.mode, entry['id'], flush=True)
                            return
                        if refusal == 'join-unknown':
                            assert isinstance(error, WorkspaceNotInitialized) and control() == (1, generation + 1, None)
                            assert gates == ['debit', 'lost-held'] and not tails
                            owner, = attempts
                            entry, = _watermark(f)['journal']
                            charge, = map(json.loads, receipts())
                            assert charge['disposition'] == 'unclosed_preparation' and charge['count'] == 1
                            if f.variant in RETIRED:
                                assert charge['logical_owner'] != f.child_owner
                                assert charge['first_cause'] == charge['refusal']
                            assert entry['id'] == charge['invocation_id'] == owner.identity
                            assert entry['session_id'] == charge['session_id'] == owner.session_id
                            assert owner.prepare_complete and not owner.launch_observed and not store._live
                            assert orch._team_moves._reservations[owner.identity].cleanup_failed
                            assert store.control(key, held=False, expected_generation=generation + 1,
                                                 actor='founder', sessions=f.org.sessions)
                            await _unknown_join(f)
                            assert not tails and [json.loads(item) for item in receipts()] == [charge]
                            return
                        if refusal == 'join-readback' and readbacks:
                            assert isinstance(error, sqlite3.DatabaseError) and error.sqlite_errorcode == sqlite3.SQLITE_AUTH
                            assert len(readbacks) == 1 and receipts() == readbacks and not capacity_errors[0].retired
                            owner, = attempts
                            row = json.loads(readbacks[0])
                            assert (row['invocation_id'], row['attempt_id'], row['session_id'], row['count']) == (
                                owner.identity, owner.refusal_attempt_id, owner.session_id, 1)
                            assert work.retirement is None and work.preparation.result() is work.owner is None
                            assert not store._live and not store._promises and not orch._team_moves._reservations
                            assert not f.queue._pending_counts and f.puts == f.takes and not f.queue._queue.qsize()
                            initial = _attempts(f)
                            await sweep_sequential(f.org, f.queue, publish=True)
                            await _join_resume(f, 0, acknowledged=False)
                            assert receipts() == readbacks and not tails and _attempts(f) == initial
                            assert before == _watermark(f) and not f.queue._queue.qsize()
                            assert work in f.queue._native_work and work in f.org._native_task_users
                            print('REFUSAL committed readback denied, retained worker veto', f.mode, flush=True)
                            return
                        assert isinstance(error, WorkspaceNotInitialized if prepared else JournalCapacity)
                        raise AssertionError(('unaccounted no-mail refusal', f.mode, n, len(receipts()))) from error
                    _idle(f)
                elif untagged:
                    await _without_callback(f, key)
                    assert not f.queue._native_work
                else:
                    await _advance(f, 'drop', drop=True)
                try:
                    if not untagged:
                        await asyncio.to_thread(orch.run_step, key, metadata)
                except (JournalCapacity, WorkspaceNotInitialized) as exc:
                    recorded = [e['payload']['count'] for e in f.db.get_audit_logs(key)
                                if e['action'] == 'task_native_launch_boundary' and e['payload']['kind'] == 'refused']
                    assert len(attempts) == n and attempts[-1].prepare_complete == prepared
                    print('UNACCOUNTED', f.scenario, type(exc).__name__, 'debits', recorded, flush=True)
                    raise AssertionError(('unaccounted manager refusal', f.scenario, recorded)) from exc
            elif (historical or f.scenario == 'paused-capacity') and n == 3:
                # Keep the rejected writer's propagated error out of native
                # dispatch. This direct call gives no queue retirement credit.
                f.drop = True
                f.permits.release()
                assert await asyncio.wait_for(f.retired.get(), 30) == key
                assert f.lost_child[:2] == ('scratch', key)
                assert f.dropped == (('scratch', key), {}, 0, 0, 0)
                try:
                    await asyncio.to_thread(orch.run_step, key, f.lost_child[2])
                except JournalCapacity as exc:
                    print('SPENT propagated after third debit', [json.loads(r)['count'] for r in receipts()], flush=True)
                    if not historical:
                        raise AssertionError('pure third debit failed to retire after Pause') from None
                    assert not exc.retired and exc.capacity_owner is attempts[2]
                else:
                    assert not historical
            else:
                f.permits.release()
                assert await asyncio.wait_for(f.retired.get(), 30) == key
                if f.errors:
                    raise f.errors[0]
        retired()
        assert len(attempts) == n, ('native refusal missing', key, n)
        if untagged:
            assert len(owned) == n and all('ordinary_return' not in (w.item[2] or {}) for w in owned)
        if not prepared:
            assert not attempts[-1].reserve_entered and attempts[-1].move_reservation is None
            assert not store._promises and not store._live and not orch._team_moves._reservations
        rows = [e['payload'] for e in f.db.get_audit_logs(key)
                if e['action'] == 'task_native_launch_boundary' and e['payload']['kind'] == 'refused']
        print('DEBIT', f.scenario, key, n, [r['count'] for r in rows], flush=True)
        assert len(rows) == n and [r['count'] for r in rows] == list(range(1, n + 1)), ('debit', n, rows)
        with closing(_reader(f)) as c:
            assert rows == [json.loads(raw) for raw, in c.execute("SELECT payload FROM audit_log WHERE task_id=? "
                "AND action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused' "
                "ORDER BY id", (key,))]
        assert all(len({r[field] for r in rows}) == n for field in ('attempt_id', 'session_id', 'invocation_id'))
        assert len({r['logical_owner'] for r in rows}) == 1
        if manager and f.variant in RETIRED:
            assert n == 1 and rows[0]['logical_owner'] != f.child_owner
            assert rows[0]['first_cause'] == rows[0]['refusal']
        assert all(r['first_cause'] == rows[0]['first_cause'] for r in rows)
        assert [r['attempt_id'] for r in rows] == [o.refusal_attempt_id for o in attempts]
        assert [r['session_id'] for r in rows] == [o.session_id for o in attempts]
        assert rows[-1]['refusal']['exception_class'] == (
            WorkspaceNotInitialized.__name__ if prepared else JournalCapacity.__name__)
        assert not any(o.commit_entered or o.attempt_committed or o.admitted or o.launch_observed for o in attempts)
        after = _watermark(f)
        assert all(after[k] == before[k] for k in ('results', 'starts', 'bindings', 'deliveries', 'inbox', 'spent'))
        if n < limit:
            assert before == after
            if join:
                if f.variant == 'paid-reuse' and n == 2:
                    assert all(e.retired for e in capacity_errors) and control() == (0, 2, None)
                    assert not tails and gates == ['debit'] * 3
                    assert f.queue.untagged_pending('scratch', key) and list(f.queue._queue._queue) == [('scratch', key, None)]
                    return
                assert not f.queue._queue.qsize() and not f.queue.untagged_pending('scratch', key)
                if refusal in ('join-pending', 'join-taken') or refusal == 'join-rival' and n == 2:
                    assert all(e.retired for e in capacity_errors) and control() == (0, 0, None)
                    if refusal == 'join-rival':
                        assert store.control(key, held=True, expected_generation=0, actor='founder', sessions=f.org.sessions)
                        assert control() == (1, 1, None)
                    await _drained(f)
                    print('JOIN before boot, retired', n, control(), f.mode, flush=True)
                    return
                puts = len(f.puts)
                if refusal == 'join-original':
                    assert n == 1 and capacity_errors[0].retired and gates == ['debit', 'debit']
                    if f.variant in DIRECT_TERMINALS:
                        expected = 'cancelled' if f.variant in DIRECT_STOPS else 'completed'
                        assert f.db.get_task(f.trigger).status == expected
                    else:
                        assert f.db.get_task(f.sibling).status == 'failed'
                    await sweep_sequential(f.org, f.queue, publish=True)
                    assert len(f.puts) == puts and before == _watermark(f) and len(receipts()) == 1
                    assert not tails and not f.queue._pending_counts and f.actions == ['done']
                    if f.variant in TERMINAL_CASES:
                        await _join_resume(f, generation, acknowledged=False)
                        assert before == _watermark(f) and len(f.puts) == puts and len(receipts()) == 1
                        assert f.db.get_task(key).block_kind == 'delegated' and not f.queue._pending_counts
                    print('ORIGINAL failure paid once, no discovery', f.mode, flush=True)
                    return
                if n == 2 and f.variant in PAID_CONTROLS:
                    await _paid_control(f, control, receipts)
                    assert not tails and gates == ['debit'] * 3
                    return
                if n == 2 and f.variant.startswith('fast-'):
                    await _fast_take(f, control, receipts)
                    assert not tails and gates == ['debit'] * 3
                    return
                if (f.variant == 'missing-sweep' and n == 1 or n == 2 and f.variant in (
                        'missing-put', 'missing-match', 'entered-put', 'entered-match')):
                    await _paid_callback_fault(f, control)
                    assert not tails and gates == ['debit'] * (n + 1)
                    assert f.puts[puts:] == [key] * int(f.variant not in ('missing-sweep', 'missing-put'))
                    return
                if refusal == 'join-sweep' and f.scenario == 'recovered-then':
                    await asyncio.to_thread(f.earlier_member)
                if refusal in ('join-resume', 'join-debt', 'join-rehold') and n == 2:
                    if refusal == 'join-resume':
                        intercept = None
                        if f.variant in ('paid-put', 'paid-match', 'paid-race-put', 'paid-race-match', *PAID_WRITERS):
                            from functools import partial
                            intercept = partial(_paid_threads, f)
                        await _join_resume(f, 0, acknowledged=True, intercept=intercept)
                    else:
                        await _join_debt(f, control, refusal == 'join-rehold')
                    assert not tails and gates == ['debit'] * 3
                    assert f.puts[puts:] == [key] * (2 if refusal == 'join-rehold' else 1)
                    assert f.queue.untagged_pending('scratch', key)
                    assert list(f.queue._queue._queue) == [('scratch', key, None)]
                    return
                if f.variant.startswith('paid-race-') and n == 1:
                    for stage in ('start', 'deliver'):
                        await _withdraw_paid(f, lambda: sweep_sequential(f.org, f.queue, publish=True), stage, False)
                        assert len(f.puts) == puts and not f.queue._pending_counts and _watermark(f) == before
                await sweep_sequential(f.org, f.queue, publish=True)
                assert f.puts[puts:] == [key] and f.queue.untagged_pending('scratch', key)
                assert list(f.queue._queue._queue) == [('scratch', key, None)]
                if refusal == 'join-sweep':
                    if f.scenario == 'recovered-then':
                        assert f.recovery_locks == ['select', 'refused', 'sweep']
                    assert paid.is_set() and receipts() == prior
                    assert gates == ['debit', 'debit'] and not tails and n == 1
                    print('REFUSAL paid join, sweep alone', f.mode, key, flush=True)
                    return
            else:
                await _periodic(f)
    if f.phase == 'intact' and (f.scenario in ('refused-child', 'manager-capacity') or refusal == 'join-capacity'):
        _check_refusal_range(f, key, ranges)
    if f.scenario == 'control-cancel':
        assert gates == ['debit'] * 4 + ['lost-after'] and not tails
        assert f.db.get_task(key).status == 'cancelled' and len(receipts()) == 3 and not after['journal']
        print('REFUSAL cancelled after debit, no failure tail', flush=True)
        return
    if paused:
        assert prices == [o.identity for o in attempts] and not tails
        if not manager:
            pending = f.db.get_task(key)
            assert (pending.status, pending.orchestration_step_count, pending.current_session_id) == (
                'pending', 0, None)
        prior = receipts()
        assert control() == (1, 1, None) and _watermark(f) == before
        _idle(f)
        assert not f.queue._queue.qsize() and not orch._team_moves._reservations
        if refusal == 'join-double':
            assert all(e.retired for e in capacity_errors) and gates == ['debit'] * 4 + ['lost-held']
            await _drained(f)
            print('JOIN before boot, retired', limit, control(), f.mode, flush=True)
            return
        assert store.control(f.parent, held=False, expected_generation=1, actor='founder', sessions=f.org.sessions)
        assert control() == (0, 2, 2)
        assert await discover_root_pause_work(f.org, f.queue, f.parent, 2)
        assert control() == (0, 2, None)
        assert [item[1] for item in f.queue._queue._queue] == [key]
        with closing(_reader(f)) as c:
            assert c.execute("SELECT action FROM audit_log WHERE task_id=? AND action IN "
                             "('task_paused','task_resumed') ORDER BY id", (f.parent,)).fetchall() == [
                                 ('task_paused',), ('task_resumed',)]
        print('SPENT release acknowledged', f.scenario, key, flush=True)
        if historical:
            # The losing process runs only on the rejected writer. Use its
            # real fourth refusal, including terminal effects and failed wake.
            with (patch.object(store, 'price_uncommitted', price_only_admission),
                  patch.object(launch_refusals, 'settle_refusal', account),
                  patch.object(run_step, '_fail_terminal_tail', tail)):
                await _without_callback(f, key)
            assert prices == [o.identity for o in attempts] and len(prices) == len(set(prices)) == 4
            assert receipts()[:-1] == prior and tails == [key] and f.puts == f.takes
            assert not f.queue._queue.qsize() and not orch._team_moves._reservations
            assert f.db.get_task(key).status == 'failed'
            assert not _watermark(f)['journal']
            _saturated_image(f)
            return
        with ExitStack() as resumed:
            if f.scenario == 'paused-capacity' or refusal == 'join-denied-paused':
                resumed.enter_context(patch.object(store, 'price_uncommitted', price_only_admission))
            pricing = resumed.enter_context(patch.object(store, 'price_uncommitted', wraps=store.price_uncommitted))
            reserve = resumed.enter_context(patch.object(orch._team_moves, 'reserve_task_uncommitted',
                                                          wraps=orch._team_moves.reserve_task_uncommitted))
            saves = resumed.enter_context(patch.object(store, 'save_journal_uncommitted',
                                                        wraps=store.save_journal_uncommitted))
            resumed.enter_context(patch.object(run_step, '_fail_terminal_tail', tail))
            resumed.enter_context(patch.object(f.queue, '_submit', submitted))
            if manager:
                resumed.enter_context(patch.object(TaskInvocation, '_manager_view', view))
                resumed.enter_context(patch.object(launch_refusals, '_current', checked))
            check = launch_refusals.check_allowance
            history = launch_refusals._history
            spent = []
            checked_at = []

            def visible(owner, logical):
                stage = 'failure' if owner in spent else 'prepare'
                _writer_suffix(f, owner, logical, history, stage)
                checked_at.append(stage)
                return history(owner, logical)

            if f.scenario in ('paused-child', 'control-paused'):
                resumed.enter_context(patch.object(launch_refusals, '_history', visible))

            def before_stage(owner):
                assert f.db._lock._is_owned() and f.conn.in_transaction
                assert owner.task.id == key and not owner.journal_entered
                assert owner.admission_generation == (f.parent, 2)
                try:
                    check(owner)
                except launch_refusals.AdmissionSpent as exc:
                    assert exc.payload == rows[-1]
                    spent.append(owner)
                    raise
                raise AssertionError('spent owner still allowed')

            resumed.enter_context(patch.object(launch_refusals, 'check_allowance', before_stage))
            stage = resumed.enter_context(patch.object(TaskInvocation, '_price_admission', autospec=True,
                                                        side_effect=TaskInvocation._price_admission))
            if f.scenario == 'paused-double':
                first, proceed = asyncio.Event(), threading.Event()
                results = []

                def race(*args, **kwargs):
                    assert not f.db._lock._is_owned() and not active
                    if len(spent) == 1:
                        loop.call_soon_threadsafe(first.set)
                        assert proceed.wait(25)
                    result = fail(*args, **kwargs)
                    results.append(result)
                    return result

                resumed.enter_context(patch.object(run_step, '_fail', race))
                f.permits.release()
                try:
                    await asyncio.wait_for(first.wait(), 15)
                    assert not stage.called and not saves.called and not pricing.called
                    await _periodic(f)
                    assert [item[1] for item in f.queue._queue._queue] == [key]
                    assert all(not call.args[0]['journal']['entries'] for call in saves.call_args_list)
                    assert all(not call.args[0]['journal']['entries'] for call in pricing.call_args_list)
                    saves.reset_mock()
                    pricing.reset_mock()
                    f.permits.release()
                    assert await asyncio.wait_for(f.retired.get(), 15) == key
                finally:
                    proceed.set()
                assert await asyncio.wait_for(f.retired.get(), 25) == key
                assert results == [True, False] and len(spent) == 2
            else:
                await _without_callback(f, key)
                assert len(spent) == 1
            retired()
            if f.scenario in ('paused-child', 'control-paused'):
                assert checked_at == ['prepare', 'failure']
            assert all(not (o.journal_entered or o.reserve_entered or o.launch_observed
                            or o.prepare_complete or o.attempt_committed) for o in spent)
            assert not stage.called and not pricing.called and not reserve.called and not saves.called
        assert receipts() == prior and tails == [key]
        after = _watermark(f)
        assert all(after[k] == before[k] for k in ('results', 'starts', 'bindings', 'deliveries', 'inbox', 'spent'))
        print('SPENT zero price, prepare, launch or additional debit', key, flush=True)
    failed = f.db.get_task(key)
    assert failed.status == 'failed' and failed.completed_at and not failed.cancelled_at
    assert failed.note.startswith('launch_refused: ' + rows[-1]['disposition'] + f'; attempts={limit};')
    if prepared:
        entry, = after['journal']
        assert entry['id'] == attempts[-1].identity and entry['phase'] == 'unknown'
        assert rows[-1]['disposition'] == 'unclosed_preparation'
        if mixed:
            assert rows[0]['disposition'] == 'bounded_admission' and rows[0]['first_cause'] == rows[0]['refusal']
        assert orch._team_moves._reservations[entry['id']].cleanup_failed
    else:
        assert not after['journal'] and not orch._team_moves._reservations
    if manager:
        expected = ['debit'] * (limit + int(limit > 1)) + ['lost-held'] * int(paused) + ['failure']
        assert gates == expected and tails == [key], (gates, expected, tails)
        assert (failed.current_session_id, failed.orchestration_step_count) == (f.previous, f.step)
        if join:
            assert failed.active_chain is None and failed.active_fanout is None
            joins = [e['id'] for e in f.db.get_audit_logs(key) if e['action'] == 'fanout_join']
            assert joins == ([f.old_join] if hasattr(f, 'old_join') else [])
        if f.scenario != JOIN_EVENT:
            await _periodic(f)
            assert after == _watermark(f) and f.puts == f.takes
    _idle(f)
    print('REFUSAL terminal', f.scenario, failed.status, limit, flush=True)


def _writer_image(f: Any) -> dict:
    """Independent committed state. Include every prior effect, even non-stage audits."""
    with closing(_reader(f)) as c:
        c.execute('BEGIN').close()
        assert c.execute('PRAGMA journal_mode').fetchone() == ('wal',)
        tables = ['tasks', 'task_results', 'task_completion_recoveries', 'workflow_seq_inbox',
                  'workflow_seq_inbox_deliveries', 'workflow_seq_consumed_notifications',
                  'workflow_seq_runs', 'workflow_seq_visits', 'ordinary_stage_proof']
        tables += ['authority_policy_v2_' + suffix for suffix in (
            'attempts', 'candidates', 'pins', 'evaluations', 'candidate_audit', 'continue_envelopes',
            'recovery_notifications', 'root_dispatch', 'session_bindings')]
        image = {table: sorted(c.execute('SELECT * FROM ' + table).fetchall(), key=repr) for table in tables}
        image['audit'] = c.execute('SELECT id,task_id,agent,action,payload,timestamp FROM audit_log ORDER BY id').fetchall()
        pairs = c.execute('SELECT id,state,result_key,attempt_key,binding_key,sid,task_cell,task_json,agent_cell,'
                          'agent_json FROM ordinary_stage_proof ORDER BY id').fetchall()
        expected = []
        for key, task, agent, action, raw, _ in image['audit']:
            if action == 'authority_policy_v2_result_stage':
                p = json.loads(raw)
                fields = (str(p['result_id']), p.get('attempt_id'), p.get('binding_id'), p.get('manager_session_id'),
                          task, p.get('root_task_id'), agent, p.get('manager_agent'))
                expected.append((key, 0, *(v.encode() if v is not None else None for v in fields)))
        assert pairs == expected
        return image


def _writer_stages(f: Any) -> list:
    return [json.loads(row[4])['stage'] for row in _writer_image(f)['audit']
            if row[3] == 'authority_policy_v2_result_stage']


@contextmanager
def _cut_projection(f: Any, stage: str, *, obligation: str | None = None):
    """Fault the real public transaction after INSERT, before its caller can recover."""
    from runtime.infrastructure.db import stage_lookup

    assert not f.db.in_transaction
    before = _writer_image(f)
    reached = []

    def fault(conn, key):
        assert conn is f.conn and conn.in_transaction and f.db._lock._is_owned()
        row, = conn.execute('SELECT a.task_id,a.agent,a.payload,p.state FROM audit_log a '
                            'JOIN ordinary_stage_proof p USING(id) WHERE id=?', (key,)).fetchall()
        payload = json.loads(row[2])
        assert (row[0], row[1], payload['stage'], row[3]) == (f.parent, MANAGER, stage, 2)
        assert key > before['audit'][-1][0] and _writer_image(f) == before
        reached.append(payload)
        raise sqlite3.IntegrityError('private projection cut')

    error = None
    with patch.object(stage_lookup, 'promote', fault):
        try:
            yield
        except sqlite3.IntegrityError as exc:
            assert str(exc) == 'private projection cut'
            error = exc
    payload, = reached
    assert not f.db.in_transaction
    after = _writer_image(f)
    if obligation:
        event = after['audit'].pop()
        assert event[1:4] == (f.parent, MANAGER, 'authority_policy_v2_housekeeping_obligation')
        note = json.loads(event[4])
        assert (note['attempt_id'], note['result_id'], note['refusal_code']) == (
            payload['attempt_id'], payload['result_id'], obligation)
        assert (note['origin_boot_id'], note['owner_attempt_id']) == (
            payload['origin_boot_id'], payload['owner_attempt_id'])
        assert f.db._v2_live_attempt_owners == f.prior_owners and note['attempt_id'] not in f.prior_owners
        assert f.db._v2_refusal_failed_owners[note['attempt_id']] == note['owner_attempt_id']
    assert before == after, [table for table in before if before[table] != after[table]]
    f.cuts.append(stage)
    print('CUT', stage, 'prior commit retained', len(before['audit']), 'obligation', obligation, flush=True)
    if error is not None:
        raise error


def _prior_attempts(f: Any) -> None:
    """Start and wait retain live admissions. Delegate alone is omitted."""
    expected = [(rid, sid, 'admitted', 'unfinalized') for action, task, sid, rid in f.entries
                if task == f.parent and action in ('start', 'wait')]
    with closing(_reader(f)) as c:
        rows = c.execute('SELECT result_id,manager_session_id,stage,finalization_state,attempt_id,owner_attempt_id '
                         'FROM authority_policy_v2_attempts ORDER BY result_id').fetchall()
    assert len(expected) == 2 and [r[:4] for r in rows] == expected
    f.prior_owners = dict(r[4:] for r in rows)
    assert len(f.prior_owners) == 2 and f.db._v2_live_attempt_owners == f.prior_owners
    assert not f.db._v2_refusal_failed_owners
    image = _writer_image(f)
    f.prior_attempts = image['authority_policy_v2_attempts']
    f.prior_stages = [row for row in image['audit'] if row[3] == 'authority_policy_v2_result_stage']
    assert [(p['result_id'], p['stage'], p['attempt_id'], p['owner_attempt_id'])
            for p in map(json.loads, (row[4] for row in f.prior_stages))] == [
                (rid, stage, key, owner) for rid, _, stage, _, key, owner in rows]
    delegate, = [r for action, _, _, r in f.entries if action == 'delegate']
    assert authenticated_omitted_result(f.db, task_id=f.parent, agent=MANAGER, result_id=delegate)
    print('ATTEMPT retained start/wait', [row[0] for row in rows], 'omitted delegate', delegate, flush=True)


def _new_stages(f: Any) -> list:
    image = _writer_image(f)
    stages = [row for row in image['audit'] if row[3] == 'authority_policy_v2_result_stage']
    assert stages[:2] == f.prior_stages
    attempts = image['authority_policy_v2_attempts']
    assert [row for row in attempts if row in f.prior_attempts] == f.prior_attempts
    assert len(attempts) == 2 + int(len(stages) > 2)
    return [json.loads(row[4])['stage'] for row in stages[2:]]


async def _admission_cut(f: Any, body: dict, binding: dict) -> None:
    sid = body['session_id']
    url = API + '/' + f.parent + '/completion'
    assert classify_task(f.db, f.parent, org_slug='scratch').kind == 'seq_source_wait_set'
    assert not _new_stages(f)
    with _cut_projection(f, 'admitted'):
        failed = await f.client.post(url, headers=f.auth, json=body)
        assert failed.status_code == 409 and failed.json()['detail']['code'] == 'sequential_history_unverified'
    assert f.db._v2_live_attempt_owners == f.prior_owners and not _new_stages(f)
    assert not f.db._v2_refusal_failed_owners
    assert f.org.sessions.get_by_session(sid) == (f.parent, MANAGER)
    assert load_session_policy_binding(db=f.db, task_id=f.parent, agent_name=MANAGER, session_id=sid) == binding


async def _admission_replay(f: Any, body: dict) -> None:
    assert f.org.sessions.get_by_session(body['session_id']) is None
    assert _new_stages(f) == ['admitted']
    with closing(_reader(f)) as c:
        (key, owner), = c.execute('SELECT attempt_id,owner_attempt_id FROM authority_policy_v2_attempts '
                                  'WHERE root_task_id=? AND manager_agent=? AND manager_session_id=?',
                                  (f.parent, MANAGER, body['session_id']))
    assert key not in f.prior_owners and f.db._v2_live_attempt_owners == {**f.prior_owners, key: owner}
    image = _writer_image(f)
    for confidence, status in ((body['confidence'], 200), (body['confidence'] - 1, 409)):
        response = await f.client.post(API + '/' + f.parent + '/completion', headers=f.auth,
                                       json=dict(body, confidence=confidence))
        assert response.status_code == status
        if status == 409:
            assert response.json()['detail']['code'] == 'workflow_callback_payload_mismatch'
        assert f.db._v2_live_attempt_owners == {**f.prior_owners, key: owner} and _writer_image(f) == image
    print('ADMISSION tracker retained then cleared, retry 200, replay 200, mismatch 409', flush=True)


def _observe_claim_schema(f: Any) -> tuple:
    """Read raw DDL and constraint metadata from a separate handle, without the release cache."""
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    with closing(_reader(f)) as c:
        c.execute('BEGIN').close()
        inventory = dict(tables={}, indexes={}, views={}, triggers={})
        ddl = []
        for kind, name, table, sql in c.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY name'):
            if sql is not None:
                ddl.append(sql)
            if name.lower().startswith('sqlite_'):
                continue
            record = inventory['indexes' if kind == 'index' else kind + 's'][name] = dict(sql=sql)
            if kind == 'table':
                record['xinfo'] = c.execute('SELECT * FROM pragma_table_xinfo(?) ORDER BY cid', (name,)).fetchall()
                record['fks'] = c.execute('SELECT * FROM pragma_foreign_key_list(?) ORDER BY id,seq', (name,)).fetchall()
                record['indexes'] = {idx: dict(origin=origin, unique=unique, partial=partial,
                    xinfo=c.execute('SELECT * FROM pragma_index_xinfo(?) ORDER BY seqno', (idx,)).fetchall())
                    for _, idx, unique, origin, partial in c.execute('SELECT * FROM pragma_index_list(?)', (name,))}
            else:
                record['tbl'] = table
                if kind == 'index':
                    record['xinfo'] = c.execute('SELECT * FROM pragma_index_xinfo(?) ORDER BY seqno', (name,)).fetchall()
        return (digest('\n'.join(ddl)), digest(json.dumps(inventory, sort_keys=True, separators=(',', ':'))),
                sum(map(len, inventory.values())))


def _attempt_cut(stack: ExitStack, f: Any) -> None:
    db = f.db
    claim = db.audit_authority_policy_v2_candidate_claim
    refusal = db.finalize_authority_policy_v2_attempt_refusal
    replaced = f.cut in ('replaced', 'winner')
    observed = _observe_claim_schema(f)
    if f.cut == 'claim':
        with db.workflow_schema_transaction() as c:
            c.execute('CREATE TABLE unrelated_observation(x TEXT UNIQUE)').close()
        changed = _observe_claim_schema(f)
        assert changed[0] != observed[0] and changed[1] != observed[1] and changed[2] == observed[2] + 1
        observed = changed

    def audit(**kw):
        assert not db.in_transaction and _new_stages(f) == ['admitted']
        f.claim_request = kw
        print('ATTEMPT claim writer', kw['result_id'], flush=True)
        with closing(_reader(f)) as c:
            (key_attempt,), = c.execute("SELECT attempt_id FROM authority_policy_v2_attempts "
                                        "WHERE result_id=? AND stage='claimed' AND finalization_state='unfinalized'",
                                        (kw['result_id'],))
            assert key_attempt not in f.prior_owners
            for table in ('authority_policy_v2_candidates', 'authority_policy_v2_pins'):
                actual = c.execute('SELECT schema_raw_digest,schema_inventory_digest,schema_object_count '
                                   'FROM ' + table + ' WHERE result_id=?', (kw['result_id'],)).fetchall()
                assert actual == [observed], (table, actual, observed)
        f.observations.append(observed)
        if f.cut != 'claim':
            return claim(**kw)
        with db._lock:
            f.conn.execute('BEGIN IMMEDIATE').close()
            try:
                key = db.insert_audit_log_uncommitted(f.parent, MANAGER, 'sentinel')
                assert claim(**kw).refusal_code == 'transaction_owned'
                assert f.conn.in_transaction and f.conn.execute('SELECT action FROM audit_log WHERE id=?',
                                                               (key,)).fetchone()[0] == 'sentinel'
                assert db._v2_live_attempt_owners == {**f.prior_owners, key_attempt: kw['owner_attempt_id']}
            finally:
                f.conn.rollback()
        with _cut_projection(f, 'claim_audited', obligation='claim_audit_missing'):
            claim(**kw)
        raise AssertionError('claim swallowed projection failure')

    def refuse(**kw):
        if f.cut == 'claim':
            f.refusal_request = kw
            return refusal(**kw)
        assert kw['refusal_code'] == 'policy_no_continue' and not db.in_transaction
        assert _new_stages(f) == ['admitted', 'claim_audited', 'evaluation_audited', 'consumed_audited']
        if replaced:
            with db.workflow_schema_transaction() as c:
                with closing(c.execute("UPDATE tasks SET current_session_id='replacement' WHERE id=? "
                                       "AND status='in_progress' AND current_session_id=?",
                                       (f.parent, kw['manager_session_id']))) as update:
                    assert update.rowcount == 1
            f.winner = _writer_image(f)['tasks']
        f.refusal_request = kw
        if f.cut == 'winner':
            return refusal(**kw)
        with _cut_projection(f, 'refused', obligation='final_commit_failed'):
            refusal(**kw)
        raise AssertionError('refusal swallowed projection failure')

    stack.enter_context(patch.object(db, 'audit_authority_policy_v2_candidate_claim', audit))
    stack.enter_context(patch.object(db, 'finalize_authority_policy_v2_attempt_refusal', refuse))


async def _attempt_result(f: Any) -> None:
    db = f.db
    claim = f.cut == 'claim'
    lost = f.cut in ('replaced', 'winner')
    print('ATTEMPT after', f.observations, f.cuts, _writer_stages(f), len(db._v2_live_attempt_owners), flush=True)
    assert len(f.observations) == 1 and db._v2_live_attempt_owners == f.prior_owners
    expected = 'owner_lost' if lost else 'refused'
    code = 'owner_lost' if lost else 'claim_audit_missing' if claim else 'final_commit_failed'
    if f.cut in ('refusal', 'replaced'):
        assert f.cuts == ['refused']
        assert _new_stages(f)[-1] == 'consumed_audited'
        outcome = await asyncio.to_thread(db.finalize_authority_policy_v2_attempt_refusal, **f.refusal_request)
        assert outcome.status == expected, outcome.status
    if claim:
        assert f.cuts == ['claim_audited']
    before = _writer_image(f)
    replay = await asyncio.to_thread(db.finalize_authority_policy_v2_attempt_refusal, **f.refusal_request)
    assert replay.status == 'already_refused' and _writer_image(f) == before, replay.status
    with closing(_reader(f)) as c:
        result = f.entries[-1][3]
        assert result == f.claim_request['result_id'] == f.refusal_request['result_id']
        assert c.execute('SELECT stage,finalization_state,refusal_code FROM authority_policy_v2_attempts '
                         'WHERE result_id=?', (result,)).fetchall() == [
            ('claimed' if claim else 'consumed_audited', expected, code)]
        assert not db._v2_refusal_failed_owners and db._v2_live_attempt_owners == f.prior_owners
        assert not replay.receipt_settled and not c.execute(
            'SELECT 1 FROM task_completion_recoveries WHERE accepted_result_id=?', (result,)).fetchall()
        completions = [json.loads(row[0]) for row in c.execute(
            "SELECT payload FROM audit_log WHERE task_id=? AND agent=? AND action='completion_report' ORDER BY id",
            (f.parent, MANAGER))]
        assert [p for p in completions if p.get('attempt_id') == replay.attempt_id] == [
            dict(attempt_id=replay.attempt_id, result_id=result, refusal_code=code)]
        assert [row[0] for row in c.execute('SELECT event FROM authority_policy_v2_candidate_audit ORDER BY id')] == (
            ['refused'] if claim else ['claimed', 'evaluated', 'consumed', 'refused'])
        assert c.execute("SELECT count(*) FROM audit_log WHERE action='escalation'").fetchone() == (int(not lost),)
        assert not c.execute('SELECT * FROM authority_policy_v2_continue_envelopes').fetchall()
    if lost:
        assert _writer_image(f)['tasks'] == f.winner
    assert _new_stages(f) == (['admitted'] if claim else [
        'admitted', 'claim_audited', 'evaluation_audited', 'consumed_audited']) + ['refused']
    print('ATTEMPT', f.cut, expected, code, 'claim schema', f.observations, flush=True)


def _publication_cut(stack: ExitStack, f: Any) -> None:
    db = f.db
    failure = db.record_authority_policy_v2_notification_publication_failure
    ack = db.acknowledge_authority_policy_v2_notification_publication
    put = f.queue.put_nowait

    def fail_put(*args, **kw):
        if (kw.get('metadata') or {}).get('authority_v2_generation'):
            assert not db.in_transaction and _writer_stages(f)[-1] == 'publish_claimed'
            f.tagged.append(kw['metadata'])
            raise asyncio.QueueFull
        return put(*args, **kw)

    def record(**kw):
        with _cut_projection(f, 'publish_failed'):
            result = failure(**kw)
            assert (result.status, result.reason) == ('failure_pending', 'failure_failed')
        f.publication = kw
        return result

    def interrupt_ack(**kw):
        with _cut_projection(f, 'published'):
            result = ack(**kw)
            assert (result.status, result.reason) == ('ack_pending', 'ack_failed')
        f.publication = kw
        return result

    f.tagged = []
    if f.cut in ('publish', 'displaced'):
        stack.enter_context(patch.object(f.queue, 'put_nowait', fail_put))
        stack.enter_context(patch.object(db, 'record_authority_policy_v2_notification_publication_failure', record))
    else:
        stack.enter_context(patch.object(db, 'acknowledge_authority_policy_v2_notification_publication', interrupt_ack))


def _publication_result(f: Any) -> None:
    db = f.db
    request = dict(f.publication)
    boot = request.pop('publisher_boot_id')
    attempt = request.pop('publication_attempt')
    assert request['result_id'] == f.causal and f.cuts == ['publish_failed'] and boot
    assert f.tagged == [dict(authority_v2_generation=f.generation, publication_attempt=attempt)]
    assert not f.queue._queue.qsize() and _writer_stages(f)[-1] == 'publish_claimed'

    def lease():
        with closing(_reader(f)) as c:
            notification, = c.execute('SELECT notification_id,state,publication_attempt,publisher_boot_id,'
                                      'lease_deadline FROM authority_policy_v2_recovery_notifications').fetchall()
            pointer, = c.execute('SELECT generation_id,state FROM authority_policy_v2_root_dispatch').fetchall()
            assert notification[0] == pointer[0] == f.generation
            return (*notification[1:], pointer[1])

    retained = lease()
    assert retained == ('publishing', attempt, boot, retained[3], 'pending') and retained[3]
    invalidate = db.invalidate_authority_policy_v2_notification_generation
    before = _writer_image(f)
    assert invalidate(**request).reason == 'not_invalidatable' and _writer_image(f) == before
    failure = db.record_authority_policy_v2_notification_publication_failure
    assert failure(**f.publication).status == 'failure_recorded'
    assert lease() == ('publishing', attempt, None, None, 'pending')
    assert _writer_stages(f).count('publish_failed') == 1
    before = _writer_image(f)
    assert failure(**f.publication).status == 'failure_recorded' and _writer_image(f) == before
    next_claim = db.claim_authority_policy_v2_notification_publication(**request)
    assert (next_claim.status, next_claim.publication_attempt) == ('claimed', attempt + 1)
    assert invalidate(**request).reason == 'not_invalidatable'
    with db.workflow_schema_transaction() as c:
        now = datetime.now(timezone.utc).isoformat()
        with closing(c.execute("UPDATE tasks SET status='cancelled',cancelled_at=?,updated_at=? WHERE id=? AND status='pending' "
                               "AND cancelled_at IS NULL", (now, now, f.parent))) as cur:
            assert cur.rowcount == 1
    cancelled = _writer_image(f)['tasks']
    with _cut_projection(f, 'invalidated'):
        outcome = invalidate(**request)
        assert (outcome.status, outcome.reason) == ('invalidation_pending', 'invalidation_failed')
    assert lease()[-1] == 'pending'
    assert invalidate(**request).status == 'invalidated'
    assert lease()[0] == 'invalidated' and lease()[-1] == 'retired'
    assert _writer_stages(f).count('invalidated') == 1
    before = _writer_image(f)
    assert before['tasks'] == cancelled
    assert invalidate(**request).status == 'already_invalidated' and _writer_image(f) == before
    print('PUBLICATION failure retained lease, replay, reclaim', attempt + 1, 'cancelled, invalidated once', flush=True)


async def _displaced_generation(f: Any) -> None:
    """Only the initial pointer retirement is a fixture write. Both generations are real."""
    from runtime.models import authority_policy_v2_canonical_json_bytes
    from runtime.orchestrator.authority import (
        authority_policy_v2_claim_eligibility,
        enqueue_task_generation_aware,
        publish_authority_policy_v2_notifications,
    )
    from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore

    db = f.db
    request = dict(f.publication)
    assert request.pop('publisher_boot_id') and request.pop('publication_attempt') == 1
    assert request['result_id'] == f.causal and f.cuts == ['publish_failed']
    assert not f.queue._queue.qsize() and f.tagged == [dict(authority_v2_generation=f.generation, publication_attempt=1)]
    get = db.get_authority_policy_v2_root_dispatch
    previous = get(f.parent)
    assert previous.state == 'pending' and previous.generation_id == f.generation
    retired = previous.model_copy(update={'state': 'retired'})
    canonical = authority_policy_v2_canonical_json_bytes(retired.model_dump(mode='json')).decode()
    with db.workflow_schema_transaction() as c:
        with closing(c.execute("UPDATE authority_policy_v2_root_dispatch SET state='retired',canonical_payload_json=? "
                               "WHERE root_task_id=? AND generation_id=? AND state='pending'",
                               (canonical, f.parent, f.generation))) as cur:
            assert cur.rowcount == 1
    assert get(f.parent) == retired
    f.actions.insert(0, 'causal')
    assert enqueue_task_generation_aware(f.org.orchestrator, f.queue, 'scratch', f.parent) == 'ordinary'
    await _advance(f, 'causal')
    _, _, sid, result = f.entries[-1]
    _settled(f, sid)
    # Retirement alone does not release the earlier envelope. The second
    # real POST is admitted, but its ordinary decision must not run.
    assert get(f.parent) == retired and not f.queue._queue.qsize()
    admitted = db.get_authority_policy_v2_attempt_for_result(result)
    assert admitted.stage == 'admitted' and admitted.finalization_state == 'unfinalized'
    assert db._v2_live_attempt_owners[admitted.attempt_id] == admitted.owner_attempt_id
    identity = dict(root_task_id=f.parent, manager_agent=MANAGER, manager_session_id=sid, result_id=result)
    owner = dict(**identity, origin_boot_id=admitted.origin_boot_id, owner_attempt_id=admitted.owner_attempt_id,
                 max_revise_rounds=authority_policy_v2_claim_eligibility(f.org.orchestrator)['max_revise_rounds'])

    # Establish the independent replacement at the writer boundary. Each
    # writer authenticates the admitted owner and its own preceding commit.
    store = AuthorityPolicyStore(db)
    for write, expected in (
        (store.claim_v2_candidate, 'claimed'),
        (store.audit_v2_candidate_claim, 'claim_audited'),
        (store.evaluate_v2_candidate, 'evaluated'),
        (store.audit_v2_candidate_evaluation, 'evaluation_audited'),
        (store.consume_v2_candidate, 'consumed'),
        (store.audit_v2_candidate_consumption, 'consumed_audited'),
    ):
        stage = write(**owner)
        assert stage.status == expected, (expected, stage.status, stage.refusal_code)
    evaluation = store.get_authenticated_v2_consumed_evaluation(**owner)
    assert evaluation.outcome == 'continue_applies' and evaluation.diagnostic_code is None
    final = store.finalize_v2_continuation(**owner)
    assert final.status == 'continued', (final.status, final.reason)
    current = get(f.parent)
    assert current.generation_id == final.generation_id and current.envelope_id == final.envelope_id
    receipt, = publish_authority_policy_v2_notifications(f.org.orchestrator, f.queue, root_task_id=f.parent)
    assert receipt['status'] == 'published' and receipt['generation_id'] == current.generation_id
    assert current.state == 'pending' and current.generation_id != f.generation
    assert sid != previous.expected_manager_session_id and current.expected_manager_session_id == sid
    assert result != f.causal and f.db.get_task(f.parent).current_session_id == sid
    queued, = f.queue._queue._queue
    assert queued[1] == f.parent and queued[2] == dict(authority_v2_generation=current.generation_id, publication_attempt=1)

    def evidence():
        with closing(_reader(f)) as c:
            c.execute('BEGIN').close()
            notifications = dict(c.execute('SELECT notification_id,state FROM authority_policy_v2_recovery_notifications'))
            replacement, = c.execute('SELECT * FROM authority_policy_v2_recovery_notifications WHERE notification_id=?',
                                     (current.generation_id,))
            pointer, = c.execute('SELECT * FROM authority_policy_v2_root_dispatch')
            return notifications, replacement, pointer

    def authenticate(old_state):
        with db.workflow_schema_transaction():
            read = db._authenticate_v2_post_final_evidence_uncommitted
            error, old = read(**request, require_dispatch_generation=False)
            assert error is None and old['generation_id'] == f.generation
            assert old['notification'].state == old_state and old['notification'].next_session_id is None
            error, new = read(**identity)
            assert error is None and new['dispatch'] == current == old['dispatch']
            assert new['notification'].state == 'published' and new['generation_id'] == current.generation_id
            assert old['envelope'].envelope_id == previous.envelope_id != current.envelope_id
            return old['attempt'].attempt_id, old['candidate'].candidate_id

    attempt, candidate = authenticate('publishing')
    prior = _writer_image(f)
    before, notification, pointer = evidence()
    assert before == {f.generation: 'publishing', current.generation_id: 'published'}
    invalidate = db.invalidate_authority_policy_v2_notification_generation
    outcome = invalidate(**request)
    assert outcome.status == 'invalidated' and outcome.dispatch_state == 'pending'
    assert get(f.parent) == current
    assert evidence() == ({**before, f.generation: 'invalidated'}, notification, pointer)
    assert _writer_stages(f).count('invalidated') == 1
    image = _writer_image(f)
    assert image['audit'][:-1] == prior['audit']
    _, task, agent, action, raw, _ = image['audit'][-1]
    assert (task, agent, action) == (f.parent, MANAGER, 'authority_policy_v2_result_stage')
    assert json.loads(raw) == dict(stage='invalidated', result_id=f.causal, attempt_id=attempt,
                                   candidate_id=candidate, envelope_id=previous.envelope_id,
                                   generation_id=f.generation, notification_id=f.generation)
    for table in prior.keys() - {'audit', 'ordinary_stage_proof', 'authority_policy_v2_recovery_notifications'}:
        assert image[table] == prior[table], table
    assert authenticate('invalidated') == (attempt, candidate)
    assert invalidate(**request).status == 'already_invalidated' and _writer_image(f) == image
    assert list(f.queue._queue._queue) == [queued]
    print('PUBLICATION displaced old invalidated once, replacement pending and published', result, flush=True)


def _returned(f: Any) -> None:
    assert f.cuts == ['published']
    ack = f.db.acknowledge_authority_policy_v2_notification_publication
    before = _writer_image(f)
    assert ack(**f.publication).status == 'publish_returned'
    after = _writer_image(f)
    assert [key for key in before if before[key] != after[key]] == ['ordinary_stage_proof', 'audit']
    assert _writer_stages(f).count('publish_returned') == 1 and 'published' not in _writer_stages(f)
    assert ack(**f.publication).status == 'publish_returned' and after == _writer_image(f)
    print('PUBLICATION consumer before ack, settled preserved, one returned', flush=True)


async def _decision_cut(f: Any) -> None:
    ack = f.db.acknowledge_authority_policy_v2_decision_dispatch

    def interrupt(**kw):
        assert kw['result_id'] == f.causal and f.spawn[1] == f.children[0]
        with _cut_projection(f, 'decision_applied'):
            result = ack(**kw)
            assert (result.status, result.reason) == ('ack_pending', 'ack_failed')
        return result

    with patch.object(f.db, 'acknowledge_authority_policy_v2_decision_dispatch', interrupt):
        await _advance(f, 'delegate')
    assert f.cuts == ['decision_applied'] and len(f.children) == 1
    _, _, sid, spending = f.entries[-1]
    assert f.spawn == (spending, f.children[0])
    call, = [c for c in f.consume.call_args_list if c.kwargs.get('result_row_id') == spending]
    assert call.args[1] == f.parent
    before = _writer_image(f)
    counts = f.consume.call_count, list(f.children), list(f.puts), list(f.inputs)
    for n, state in enumerate(('claimed', 'refused', 'refused')):
        with closing(_reader(f)) as c:
            assert c.execute('SELECT d.generation_id,d.state,n.state,n.next_session_id,e.lifecycle_state,'
                'e.spending_result_id,e.decision_state FROM authority_policy_v2_root_dispatch d '
                'JOIN authority_policy_v2_continue_envelopes e USING(root_task_id,envelope_id) '
                'JOIN authority_policy_v2_recovery_notifications n USING(root_task_id,envelope_id,result_id) '
                'WHERE n.notification_id=d.generation_id').fetchall() == [
                    (f.generation, 'retired', 'settled', sid, 'consumed', spending, state)]
            assert c.execute('SELECT block_kind,current_session_id FROM tasks WHERE id=?', (f.parent,)).fetchone() == (
                'delegated', sid)
        now = _writer_image(f)
        assert now['tasks'] == before['tasks'] and now['task_results'] == before['task_results']
        assert counts == (f.consume.call_count, f.children, f.puts, f.inputs)
        observed = [json.loads(row[4])['stage'] for row in now['audit']
                    if row[3] == 'authority_policy_v2_result_stage' and json.loads(row[4]).get('spending_result_id') == spending]
        assert observed == ['spent', 'decision_claimed'] + ['decision_dispatch_interrupted'] * (state == 'refused')
        if n == 2:
            assert before == now
            break
        before = now
        await asyncio.to_thread(run_step._consume_completion_report, *call.args, result_row_id=spending)
    print('DECISION applied cut, refused once, repeat skipped, one child', f.children[0], flush=True)


def _observe_allocation(stack: ExitStack, f: Any) -> None:
    """Observe committed rows before the real publisher announces the allocation."""
    audit = f.org.orchestrator._audit
    fanout = f.scenario == 'recovered-last'
    method = 'log_fanout_spawned' if fanout else 'log_chain_auto_advance'
    announce = getattr(audit, method)

    def before(**kwargs: Any) -> None:
        child = kwargs['children_ids'][-1] if fanout else kwargs['spawned_child_id']
        with closing(_reader(f)) as peer:
            peer.execute('BEGIN')
            assert peer.execute('SELECT parent_task_id,status FROM tasks WHERE id=?', (child,)).fetchone() == (
                f.parent, 'pending')
            assert not peer.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action IN "
                                    "('fanout_spawned','chain_auto_advance')", (f.parent,)).fetchone()
            f.allocation = peer.execute("SELECT id,agent,action,payload FROM audit_log WHERE task_id=? "
                "AND action IN ('task_created','task_attribute_set','task_attachment_added') ORDER BY id",
                (child,)).fetchall()
            assert len(f.allocation) == len(f.refs) + (f.variant != 'links') + (f.variant == 'combined')
            key, = peer.execute("SELECT definition_id FROM task_attribute_definition_versions "
                                "WHERE key='extra' AND version=1").fetchone()
        # The same actor can edit an unset key at revision one even in this gap.
        with f.db._lock, f.db._attribute_writer():
            f.db._write_task_attribute_changes_uncommitted(child, [dict(op='set', value='private',
                definition_id=key, expected_revision=0, expected_version=1)], actor_id=MANAGER, actor_kind='agent')
        announce(**kwargs)
        for revision, update in enumerate((dict(op='set', value='later'), dict(op='clear')), 1):
            with f.db._lock, f.db._attribute_writer():
                f.db._write_task_attribute_changes_uncommitted(child, [dict(update, definition_id=key,
                    expected_revision=revision, expected_version=1)], actor_id=MANAGER, actor_kind='agent')

    stack.enter_context(patch.object(audit, method, before))


def _check_allocation(f: Any, child: str) -> None:
    fanout = f.scenario == 'recovered-last'
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        step, raw = peer.execute("SELECT id,payload FROM audit_log WHERE action='orchestration_step' "
            "AND task_id=? AND json_extract(payload,'$.step_number')=3", (f.parent,)).fetchone()
        decision = json.loads(raw)['decision']
        announced, actor, raw = peer.execute('SELECT id,agent,payload FROM audit_log WHERE task_id=? AND action=?',
            (f.parent, 'fanout_spawned' if fanout else 'chain_auto_advance')).fetchone()
        announcement = json.loads(raw)
        if fanout:
            assert actor == MANAGER and announcement == dict(agent=MANAGER, width=2, children_ids=[f.sibling, child])
            lower = step
        else:
            assert actor == 'orchestrator' and announcement == dict(leg_index=1, triggering_child_id=f.sibling,
                triggering_verdict=None, spawned_child_id=child, chain_origin_step_audit_id=step)
            lower, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='completion_report'",
                                  (f.sibling,)).fetchone()
            assert step < lower
        launches = peer.execute("SELECT id,action FROM audit_log WHERE task_id=? AND action IN "
            "('session_start','task_native_launch_boundary') ORDER BY id", (child,)).fetchall()
        assert {r[1] for r in launches} == {'session_start', 'task_native_launch_boundary'}
        assert all(i > announced for i, _ in launches)
        if f.variant in RETRY_SELECTIONS:
            edits, expected = RETRY_SELECTIONS[f.variant]
            leg = decision['children'][0] if fanout else decision
            assert {k: leg[k] for k in ('model', 'reasoning_effort') if k in leg} == edits
            assert leg['revisit_of_task_id'] == f.remote
            stored = peer.execute('SELECT model_override,reasoning_effort_override,override_source,'
                'revisit_of_task_id FROM tasks WHERE id=?', (f.sibling,)).fetchone()
            assert stored == (*expected, f.remote)
            fields = {k: v for k, v in zip(('model_override', 'reasoning_effort_override', 'override_source'),
                                             expected, strict=True) if v is not None}
            records = peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? "
                                   "AND action='task_created'", (f.sibling,)).fetchall()
            assert [(a, json.loads(raw)) for _, a, raw in records] == ([(expected[2], fields)] if fields else [])
            start, raw = peer.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND action='session_start'",
                                      (f.sibling,)).fetchone()
            assert all(step < i < (announced if fanout else start) for i, _, _ in records)
            pair = json.loads(raw)
            assert (pair['model'], pair['reasoning_effort']) == (expected[0] or 'gpt-5-target', expected[1] or 'high')
            assert peer.execute('SELECT model_override,reasoning_effort_override,override_source FROM tasks '
                                'WHERE id=?', (child,)).fetchone() == (None, None, None)
            print('RETRY selection', f.mode, f.sibling, edits, expected, flush=True)
            return
        assert all(lower < row[0] < announced for row in f.allocation)
        links = peer.execute('SELECT ordinal,storage_key,display_name,uploaded_by,content_type '
                             'FROM task_attachments WHERE task_id=? ORDER BY ordinal', (child,)).fetchall()
        uploader = MANAGER if fanout else 'orchestrator'
        assert links == [(i, r['storage_key'], r['display_name'], uploader, 'text/plain')
                         for i, r in enumerate(f.refs)]
        assert [(a, json.loads(raw)) for _, a, kind, raw in f.allocation if kind == 'task_attachment_added'] == [
            (uploader, dict(r, uploaded_by=uploader, content_type='text/plain')) for r in f.refs]
        changes = peer.execute('SELECT v.key,e.revision,e.source,e.actor_id,e.new_value_json '
            'FROM task_attribute_value_events e JOIN task_attribute_definition_versions v '
            'ON v.definition_id=e.definition_id AND v.version=e.definition_version WHERE e.task_id=? '
            'ORDER BY e.event_id', (child,)).fetchall()
        initial = [('label', 1, 'admission', MANAGER, '"private"')] if f.variant != 'links' else []
        assert changes == initial + [('extra', 1, 'edit', MANAGER, '"private"'),
                                     ('extra', 2, 'edit', MANAGER, '"later"'), ('extra', 3, 'clear', MANAGER, None)]
        print('ALLOCATION', f.mode, lower, [(r[0], r[2]) for r in f.allocation], announced, launches, flush=True)


def _attribute_history(f: Any, child: str, *, cleared: bool) -> dict[str, str]:
    with closing(_reader(f)) as c:
        ids = dict(c.execute("SELECT key,definition_id FROM task_attribute_definition_versions WHERE version=1"))
        admission = c.execute("SELECT definition_id,value_json FROM task_attribute_initial_values "
                              "WHERE task_id=?", (child,)).fetchall()
        events = c.execute("SELECT definition_id,revision,source,new_value_json,note,actor_id "
                           "FROM task_attribute_value_events WHERE task_id=? ORDER BY event_id", (child,)).fetchall()
    supplied = f.scenario == 'attribute-edit'
    assert admission == ([(ids['label'], '"private"')] if supplied else [])
    expected = [(ids['label'], 1, 'admission', '"private"', None, MANAGER)] if supplied else []
    expected.extend([(ids['extra'], 1, 'edit', '"second"', 'added', 'founder'),
                     (ids['another'], 1, 'edit', '"private"', None, MANAGER)])
    if cleared:
        expected.append((ids['extra'], 2, 'clear', None, None, 'founder'))
    assert events == expected, events
    for key in ('extra', 'another'):
        assert f.db.get_task_attribute(child, ids[key])['initial'] == {'state': 'unset'}
    print('ATTRIBUTES', f.mode, 'supplied', supplied, 'cleared', cleared, events, flush=True)
    return ids


async def _first_edit(f: Any, child: str, *, clear: bool) -> None:
    ids = dict(f.conn.execute("SELECT key,definition_id FROM task_attribute_definition_versions WHERE version=1"))
    change = dict(definition_id=ids['extra'], expected_version=1, expected_revision=int(clear))
    change.update(dict(op='clear') if clear else dict(op='set', value='second', note='added'))
    response = await f.client.put(f'{API}/{child}/attributes', headers=f.auth, json={'changes': [change]})
    assert response.status_code == 200, response.status_code
    if not clear:
        # Same actor, value and revision as the initial set on a different definition.
        with f.db._lock, f.db._attribute_writer():
            f.db._write_task_attribute_changes_uncommitted(child, [dict(op='set', value='private',
                definition_id=ids['another'], expected_revision=0, expected_version=1)],
                actor_id=MANAGER, actor_kind='agent')
    _attribute_history(f, child, cleared=clear)


def _event_identity(f: Any) -> tuple:
    source = f.db.get_task(f.parent)
    f.step, f.previous = source.orchestration_step_count, source.current_session_id
    assert source.block_kind == 'delegated'
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        result, = peer.execute('SELECT id FROM task_results WHERE task_id=? AND session_id=?',
                               (f.parent, f.previous)).fetchone()
        receipt = peer.execute('SELECT id FROM workflow_seq_consumption_receipts WHERE result_id=?',
                               (result,)).fetchone()
        unread = tuple(row[0] for row in peer.execute('SELECT notification_id FROM workflow_seq_inbox '
            'EXCEPT SELECT notification_id FROM workflow_seq_consumed_notifications ORDER BY 1'))
        members = tuple(row[0] for row in peer.execute("SELECT id FROM tasks WHERE parent_task_id=? "
            "AND status='pending' ORDER BY created_at,rowid", (f.parent,)))
    return f.previous, f.step, result, receipt[0] if receipt else None, unread, source.active_chain, source.active_fanout, members


async def _spent_join_witness(shell: dict, f: Any) -> None:
    """Capture a genuine earlier winner for the opposite-purpose injection."""
    with patch.object(f, 'scenario', 'direct-terminal'), patch.object(f, 'variant', 'sole-stop'), \
            patch.object(f, 'actions', ['start', 'wait', 'delegate', 'done']), patch.object(f, 'children', []):
        await _prefix(shell, f)
        assert not _unread(f)
        # Close this separate root without retaining a cleanup obligation.
        f.actions[:] = ['escalate']
        with patch.object(f, 'ending', 'escalate'):
            await _advance(f, 'escalate')
        await _drained(f)
        sid = f.entries[-1][2]
        _settled(f, sid)
        winner, = [c for c in f.commits if c.session_id == sid]
        assert winner.admitted and not winner.event_owner and winner.join_owner
        assert f.db.get_task(f.parent).status == 'escalated'
        f.spent_join = winner.join_owner
        assert f.spent_join[1][9:11] == (3, f.previous)
        print('PURPOSE earlier real spent Join', f.parent, sid, flush=True)
    del f.step, f.previous


async def _event_across_join(f: Any) -> None:
    child, = f.children
    assert f.purpose[5] and f.purpose[7] == (child,) and f.purpose[4] and f.step == 2
    taken, release = asyncio.Event(), asyncio.Event()
    consume = f.queue._consume

    async def gated(dispatcher, item):
        if item[1] == child:
            taken.set()
            await asyncio.wait_for(release.wait(), 30)
        await consume(dispatcher, item)

    with patch.object(f.queue, '_consume', gated):
        assert f.queue._queue._queue[0][1] == child
        f.permits.release()
        try:
            await asyncio.wait_for(taken.wait(), 10)
            assert not f.org.orchestrator._team_moves._reservations
            if not f.queue._queue.qsize():
                await asyncio.to_thread(f.org.orchestrator._workflow_continuation.wake, f.parent)
            await _refusals(f, f.parent)
            assert not f.db.get_task(f.parent).active_chain and f.db.get_task(child).status == 'pending'
        finally:
            release.set()
        assert await asyncio.wait_for(f.retired.get(), 30) == child
        if f.errors:
            raise f.errors[0]
        assert f.db.get_task(child).status == 'completed'
        assert not f.queue._queue.qsize() and f.puts == f.takes
        assert not f.db.get_task(f.parent).active_chain and not f.db.get_children(child)
        _idle(f)
        print('REFUSAL unread across live then, gated child retired', flush=True)


def _submit_held(f: Any, key: str, *, pending: bool = False, slug: str = 'scratch') -> asyncio.Event:
    """Take and submit on the loop, leaving both registrations in place."""
    from runtime.daemon.dispatcher import Dispatcher

    queue = f.queue
    attachment = f.state.orgs[slug]
    assert queue._queue.qsize() == int(pending)
    running = queue._run_owned
    entered, f.allow_work = asyncio.Event(), asyncio.Event()

    async def held(work: Any) -> None:
        assert work in queue._native_work and work in attachment._native_task_users
        assert work.item == (slug, key, None) and work.attachment is attachment
        entered.set()
        await asyncio.wait_for(f.allow_work.wait(), 35)
        await running(work)

    if not pending:
        queue.enqueue(slug, key)
    assert queue.untagged_pending(slug, key)
    item = f.observe_take(queue._queue.get_nowait())
    with patch.object(queue, '_run_owned', held):
        f.held_work = queue._submit(Dispatcher(f.state), item)
    assert f.held_work in queue._native_work and f.held_work in attachment._native_task_users
    assert not queue._pending_counts and f.held_work.invocation is None
    print('CUSTODY registered before dispatch', f.mode, key, flush=True)
    return entered


async def _register_held(f: Any, key: str) -> None:
    await asyncio.wait_for(_submit_held(f, key).wait(), 5)


@asynccontextmanager
async def _thread_user(f: Any):
    """Run only the real native owner and its harmless callable. No thread turn."""
    from runtime.daemon.thread_runner import _await_invocation_worker
    from runtime.infrastructure.thread_admission import ThreadLifecycle
    from runtime.orchestrator.thread_move import ThreadPreparation

    admission = f.org.orchestrator._team_moves.threads
    state = ThreadLifecycle(org_slug='scratch', invocation_id=701, thread_id='THR-private',
                            agent_id='s3_alt', session_id='sess-private', preparation_id='private-prep')
    inv = SimpleNamespace(id=state.invocation_id, thread_id=state.thread_id, agent_name=state.agent_id, started_at=None)
    owner = ThreadPreparation(admission, inv, state)
    loop = asyncio.get_running_loop()
    entered, release = asyncio.Event(), threading.Event()

    def harmless() -> str:
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(40)
        return 'returned'

    task = asyncio.create_task(_await_invocation_worker(f.org, owner, harmless))
    try:
        await asyncio.wait_for(entered.wait(), 10)
        worker, = owner._invocation_workers
        assert worker.owner is owner and worker.entered.is_set() and not worker.returned.is_set()
        assert worker.key == (inv.id, inv.agent_name, inv.thread_id, state.session_id, state.preparation_id)
        assert worker in f.org._native_task_users and worker not in f.queue._native_work
        try:
            f.org._assert_runners_idle(thread_releases=False)
        except RuntimeError as exc:
            assert 'native_tasks_in_flight' in str(exc)
        else:
            raise AssertionError('thread worker lost close pin')
        f.thread_user = worker
        yield
        assert worker in f.org._native_task_users and not worker.returned.is_set()
    finally:
        release.set()
        assert await asyncio.wait_for(task, 10) == 'returned'
    assert worker.returned.is_set() and worker not in f.org._native_task_users


def _feedback_fault(f: Any, conn: sqlite3.Connection) -> tuple[str, list]:
    """Choose one contradiction. Keep exact originals, including data outside the watermark."""
    event = f.pair_events[4][0]

    def payload(key: int) -> str:
        with closing(conn.execute('SELECT payload FROM audit_log WHERE task_id=? AND id=?', (f.sibling, key))) as c:
            (raw,), = c.fetchall()
        return raw

    if f.prior == 'retry-repeat':
        assert f.step == 5 and len(f.atomic_turns) == 2 and f.children != [f.fourth]
        with closing(conn.execute("SELECT payload FROM audit_log WHERE id=? AND task_id=? AND action='completion_report'",
                                  (f.fourth_report, f.fourth))) as c:
            (raw,), = c.fetchall()
        body = json.loads(raw)
        assert body['confidence'] == 80 and body['task_id'] == f.fourth
        assert tuple(conn.execute('SELECT confidence_score FROM task_results WHERE task_id=?',
                                  (f.fourth,)).fetchone()) == (80,)
        return 'ordinary_report_body', [('audit_log', f.fourth_report, 'payload', raw,
                                         json.dumps(dict(body, confidence=79)))]
    if f.prior in PRIOR_WAITS:
        resume = f.wait_events[4][0]
        raw = payload(resume)
        body = json.loads(raw)
        assert body == _resume_payload(f, 1)
        if f.prior in ('wait-again', 'wait-delayed'):
            second = _resume_payload(f, 2)
            assert json.loads(payload(f.wait_events[9][0])) == second
            assert conn.execute('SELECT blocked_on_job_ids IS NULL FROM tasks WHERE id=?',
                                (f.sibling,)).fetchone()[0] == 1
            for job, status in (body['job_outcomes'] | second['job_outcomes']).items():
                assert tuple(conn.execute('SELECT task_id,agent_name,status FROM jobs WHERE id=?', (job,)).fetchone()
                             ) == (f.sibling, MANAGER, status)
        if f.prior == 'wait-delayed':
            assert tuple(conn.execute("SELECT task_id,agent_name,status FROM jobs WHERE id='JOB-903'").fetchone()
                         ) == (f.sibling, MANAGER, 'completed')
            assert second['triggering_job_id'] == 'JOB-101' and 'JOB-903' not in {
                *body['blocking_job_ids'], *second['blocking_job_ids']}
            resume = f.wait_events[9][0]
            return 'ordinary_feedback_wait', [('audit_log', resume, 'payload', payload(resume),
                                                json.dumps(dict(second, triggering_job_id='JOB-903')))]
        assert body['job_outcomes']['JOB-101'] == 'completed'
        body['job_outcomes']['JOB-101'] = 'failed'
        return 'ordinary_feedback_wait', [('audit_log', resume, 'payload', raw, json.dumps(body))]
    if f.prior == 'aliases':
        with closing(conn.execute("SELECT rowid,reserved_at FROM task_attribute_key_owners "
                                 "WHERE key='current' AND definition_id=?", (f.alias_id,))) as c:
            (row, stamp), = c.fetchall()
        return 'ordinary_chain_feedback', [('task_attribute_key_owners', row, 'reserved_at', stamp, 'other')]
    if f.prior in PRIOR_MIDDLE:
        assert [e[0] for e in f.pair_events if e[2] == 'orchestration_step'
                and e[3]['decision']['action'] == 'feedback'] == f.clear_ids
        if f.prior == 'middle-wait':
            with closing(conn.execute("SELECT payload FROM audit_log WHERE task_id=? AND id=? "
                                      "AND action='task_resumed_from_jobs'", (f.middle, f.y_resume))) as c:
                (raw,), = c.fetchall()
            body = json.loads(raw)
            assert body == _resume_payload(f, 1)
            assert tuple(conn.execute("SELECT task_id,agent_name,status FROM jobs WHERE id='JOB-999'").fetchone()
                         ) == (f.middle, WORKER, 'completed')
            body['job_outcomes']['JOB-999'] = 'failed'
            return 'ordinary_feedback_wait', [('audit_log', f.y_resume, 'payload', raw, json.dumps(body))]
        with closing(conn.execute('SELECT rowid,brief FROM tasks WHERE id=? AND parent_task_id=?',
                                  (f.middle, f.sibling))) as c:
            (row, brief), = c.fetchall()
        assert brief == 'Middle work'
        return 'ordinary_feedback_allocation', [('tasks', row, 'brief', brief, 'Other work')]
    if f.prior in PRIOR_SAVED:
        with closing(conn.execute('SELECT id,session_id FROM task_results WHERE task_id=?', (f.target,))) as c:
            (row, sid), = c.fetchall()
        assert (sid, f.x_post['decision']['action']) == f.decoded_x
        return 'ordinary_competing_owner', [('task_results', row, 'session_id', sid, 'foreign')]
    if f.prior.startswith('retry-') or f.prior == 'aliases-between':
        raw = payload(event)
        body = json.loads(raw)
        system, reason = f.pair_rows[1][0], f.pair_rows[1][5]
        assert body['decision']['reason'] == reason
        if f.prior == 'aliases-between':
            wrong = "Invalid task attributes: {'attributes.prior': ['unknown_key'], 'attributes.current': ['unknown_key']}"
        elif f.prior == 'retry-fanout':
            wrong = reason.replace("child 1: FAILED child retry for 's3_alt'", "child 2: FAILED child retry for 's3_review'")
        elif f.prior in PRIOR_LOOKUPS:
            wrong = reason.replace(_retry_rejection(f), 'retry_not_found' if f.prior.endswith('-carrier')
                                   else 'retry_not_failed')
        elif f.prior == 'retry-earlier':
            wrong = reason.replace('no_verified_supersession', 'retry_not_failed')
        else:
            wrong = reason.replace('retry_not_failed', 'retry_agent_mismatch' if f.prior == 'retry-self'
                                   else 'no_verified_supersession')
        assert wrong != reason
        body['decision']['reason'] = wrong
        return 'ordinary_feedback_reason', [('task_results', system, 'output_summary', reason, wrong),
                                            ('audit_log', event, 'payload', raw, json.dumps(body))]
    if f.prior == 'two-clears':
        assert f.pair_events[3][0] < f.trigger_gap < event < f.pair_events[5][0]
        return 'ordinary_chain_feedback', [('audit_log', event, 'id', event, f.trigger_gap)]
    return 'ordinary_feedback_pair', [('audit_log', event, 'id', event, f.hole)]


def _check_fault(f: Any, conn: sqlite3.Connection, changed: bool) -> None:
    for table, key, field, original, replacement in f.fault_cells:
        expected = replacement if changed else original
        with closing(conn.execute(f'SELECT {field} FROM {table} WHERE rowid=?',
                                  (expected if field == 'id' else key,))) as c:
            assert [tuple(row) for row in c] == [(expected,)]


def _move_feedback(f: Any, *, writer: bool = False, restore: bool = False) -> None:
    """Change one writer fact. A losing claim must roll its own change back."""
    assert f.conn.in_transaction == writer
    with ExitStack() as stack:
        conn = f.conn
        if not writer:
            conn = stack.enter_context(closing(sqlite3.connect(f.db_path, timeout=0)))
            stack.enter_context(conn)
            assert conn.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
            conn.execute('BEGIN IMMEDIATE').close()
        if not restore:
            f.expected_loss, f.fault_cells = _feedback_fault(f, conn)
        _check_fault(f, conn, restore)
        for table, key, field, original, replacement in f.fault_cells:
            old, new = (replacement, original) if restore else (original, replacement)
            if field == 'reserved_at':
                sql = ("INSERT OR REPLACE INTO task_attribute_key_owners(rowid,key,definition_id,reserved_at) "
                       "SELECT rowid,key,definition_id,? FROM task_attribute_key_owners WHERE rowid=? "
                       "AND reserved_at=? AND key='current'")
                args = new, key, old
            elif table == 'tasks':
                assert f.prior in PRIOR_MIDDLE and field == 'brief'
                sql = 'UPDATE tasks SET brief=? WHERE rowid=? AND brief=? AND id=? AND parent_task_id=?'
                args = new, key, old, f.middle, f.sibling
            else:
                sql = f'UPDATE {table} SET {field}=? WHERE rowid=? AND {field}=? AND task_id=?'
                owner = f.target if field == 'session_id' else f.sibling
                if f.prior == 'middle-wait':
                    owner = f.middle
                elif f.prior == 'retry-repeat':
                    owner = f.fourth
                args = new, old if field == 'id' else key, old, owner
            with closing(conn.execute(sql, args)) as changed:
                assert changed.rowcount == 1
        _check_fault(f, conn, not restore)
        if f.prior in PRIOR_SAVED:
            with closing(conn.execute('SELECT count(*),sum(session_id=?) FROM task_results WHERE task_id=?',
                                      (f.decoded_x[0], f.target))) as c:
                assert tuple(c.fetchone()) == (1, int(restore))
    print('HISTORY fault', f.mode, f.expected_loss, [(t, k, col) for t, k, col, _, _ in f.fault_cells],
          'writer' if writer else 'restore' if restore else 'peer', flush=True)


@asynccontextmanager
async def _custody_cut(f: Any):
    """One isolated intervention, after earlier checks have read the intact state."""
    from runtime.daemon.dispatcher import Dispatcher
    from runtime.orchestrator import launch_refusals, task_pause
    from runtime.orchestrator.ordinary_return import _Dispatch
    from runtime.orchestrator.task_pause import TaskInvocation, fingerprint

    queue = f.queue
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    moves = f.org.orchestrator._team_moves
    bridge = f.org.orchestrator._workflow_continuation
    store = f.db._task_pause_store
    submit, select = queue._submit, Dispatcher.select_join
    live, eligible_now = _Dispatch.retired_custody, task_pause.eligible
    prepare, commit = TaskInvocation._prepare, TaskInvocation._commit_local
    view, refusal_view = TaskInvocation._manager_view, launch_refusals._refusal_owner
    publish = bridge.ordinary_delivery
    on_loop = queue._publish_on_loop
    price, reserve = store.price_uncommitted, moves.reserve_task_uncommitted
    works, selections, prepared, reservations, prices, dispatches = [], [], [], [], [], []
    f.custody_reads = []
    tagged = f.gate.startswith('tagged-')
    pair = f.gate.removeprefix('tagged-').removeprefix('pair-') if 'pair-' in f.gate else None
    feedback = f.prior in PRIOR_FEEDBACK
    active, roster = threading.local(), threading.local()
    acquired, release = threading.Event(), threading.Event()
    sequence = []
    other = ('scratch', 'TASK-999998')
    transitions = {}
    native_guard = queue._native_lock
    acquire, retire = f.org._acquire_native_task, f.org._release_native_task

    def entering(work: Any) -> bool:
        accepted = acquire(work)
        if accepted and getattr(work, 'attachment', None) is f.org:
            # Observe the real half-transition, without yielding the loop
            # or waiting for another thread inside the critical section.
            assert threading.get_ident() == loop_thread and native_guard.locked()
            assert work in f.org._native_task_users and work not in queue._native_work
            transitions[work] = ['attachment']
        return accepted

    def leaving(work: Any) -> None:
        retire(work)
        if work in transitions:
            assert threading.get_ident() == loop_thread and native_guard.locked()
            assert work not in f.org._native_task_users and work in queue._native_work
            transitions[work].append('removing')

    def holder() -> None:
        try:
            with queue._admission_lock:
                assert queue._reserve_bounded_enqueue(*other)
                try:
                    sequence.append('held')
                    acquired.set()
                    assert release.wait(15), 'unrelated reservation timed out'
                    sequence.append('released')
                finally:
                    queue._release_bounded_enqueue(other)
        except BaseException as exc:
            f.errors.append(exc)
            acquired.set()

    rival = threading.Thread(target=holder, name='unrelated-reservation')

    @contextmanager
    def scope(stage: str, owner: Any):
        previous = getattr(active, 'stage', None)
        active.stage = stage
        try:
            if stage == f.gate and not acquired.is_set():
                assert threading.get_ident() != loop_thread and not f.db._lock._is_owned()
                assert not queue._admission_lock._is_owned() and not moves.gate._is_owned()
                rival.start()
                assert acquired.wait(5) and sequence == ['held']
            yield
        finally:
            if stage == f.gate:
                release.set()
            active.stage = previous

    def sampled(proof: Any, org: Any) -> None:
        stage = getattr(active, 'stage', None)
        if (stage is None or proof.source != f.parent
                or stage in ('debit', 'failure') and getattr(f, 'deciding_refusal', None) != stage):
            return live(proof, org)
        assert org is f.org and f.db._lock._is_owned()
        key = f.retired_child.item[1] if feedback else f.older if tagged else f.trigger
        assert key in proof.retired
        if feedback:
            assert f.sibling in proof.retired
            if f.prior in PRIOR_CLEARS:
                assert all(t in proof.retired for t in f.triggers)
                if f.prior in PRIOR_DOUBLE:
                    first, second = f.triggers
                    assert second == f.inner
                    if f.prior in PRIOR_MIDDLE:
                        assert f.middle in proof.retired
                        assert key == (f.middle if f.gate == 'late-prepare' else first)
                        _feedback_worker(f, f.db.get_task(f.middle).current_session_id)
                    else:
                        assert key == first
                    _feedback_worker(f, f.db.get_task(second).current_session_id)
                    print('CUSTODY one producer only', stage, key, 'second retired', second, flush=True)
        if stage in ('prepare', 'tagged-prepare', 'claim', 'debit', 'failure'):
            assert getattr(roster, 'owner', None) is prepared[0]
            if stage not in ('debit', 'failure'):
                assert f.conn.in_transaction
        if stage == 'tagged-select':
            assert not works
        else:
            work, = works
            assert work in queue._native_work and work in org._native_task_users
        if f.gate == 'thread':
            assert f.thread_user in org._native_task_users and not f.thread_user.returned.is_set()
        if f.gate == 'peer':
            peer = f.state.orgs['peer']
            assert peer is not org and peer.db is not org.db and peer.orchestrator._queue is queue
            assert f.held_work.item == ('peer', key, None) and f.held_work.attachment is peer
            assert f.held_work in queue._native_work and f.held_work in peer._native_task_users
            assert f.held_work not in org._native_task_users and not f.held_work.task.done()
            print('CUSTODY other attachment same local ID', stage, key, flush=True)
        contended = stage == f.gate and not release.is_set()
        if contended:
            assert sequence == ['held'] and other in queue._admission_reservations
            assert threading.current_thread() is not rival and not queue._admission_lock._is_owned()
            sequence.append('read')
        f.custody_reads.append(stage)
        print('CUSTODY read', f.mode, stage, key, 'contended', contended, flush=True)
        try:
            live(proof, org)
            if feedback and not pair:
                from concurrent.futures import Future
                from runtime.daemon.queue import _Publication

                work = f.retired_child
                assert work.item[1] == key and work not in queue._native_work and work not in org._native_task_users
                with patch.object(queue, '_native_work', {*queue._native_work, work}):
                    assert not proof.custody.current(queue)
                with patch.object(org, '_native_task_users', {*org._native_task_users, work}):
                    assert not proof.custody.current(queue)
                pending = _Publication()
                pending.register(Future())
                with patch.dict(org._uncertain_publications, {work: [pending]}):
                    assert pending.has_unretired_puts() and not proof.custody.current(queue)
                assert proof.custody.current(queue)
                print('CUSTODY one-sided and uncertain denied then restored', f.mode, stage, key, flush=True)
            if f.gate == 'thread':
                from runtime.daemon.queue import _Publication
                from concurrent.futures import Future
                worker = f.thread_user
                with patch.object(worker, 'key', (*worker.key[:-1], 'wrong-preparation')):
                    assert not proof.custody.current(queue)
                uncertain = _Publication()
                uncertain.register(Future())
                assert uncertain.has_unretired_puts()
                with patch.dict(org._uncertain_publications, {worker: [uncertain]}):
                    assert not proof.custody.current(queue), 'unconfirmed publication admitted'
                assert proof.custody.current(queue)
                print('CUSTODY thread mismatch and uncertain put veto', stage, flush=True)
        except Exception as exc:
            print('CUSTODY refused', f.mode, stage, getattr(exc, 'code', type(exc).__name__), flush=True)
            raise
        finally:
            if contended:
                release.set()

    def submitted(dispatcher: Any, item: tuple) -> Any:
        work = submit(dispatcher, item)
        if work in transitions:
            assert work in queue._native_work and work in f.org._native_task_users
            transitions[work].append('both')
        if item[1] == f.parent and hasattr(f, 'retired_child') and getattr(f, 'step', None) == (
                5 if f.prior in PRIOR_REPEAT else 4 if tagged or feedback else 3):
            assert work.attachment is f.org and work in queue._native_work and work in f.org._native_task_users
            assert work.overlap == ((f.held_work,) if f.gate in ('select', 'recheck', 'live-retry') else ())
            if tagged:
                assert item[2]['ordinary_return'] is f.deliveries[-1]
            else:
                assert item[2] is None
            works.append(work)
        return work

    def selected(dispatcher: Any, task: str, overlap: tuple, *, attachment: Any) -> Any:
        if task != f.parent or not works:
            return select(dispatcher, task, overlap, attachment=attachment)
        assert overlap == (f.held_work,) and attachment is f.org and not f.held_work.task.done()
        with scope('select', None):
            owner = select(dispatcher, task, overlap, attachment=attachment)
        if f.gate == 'live-retry':
            assert owner.selecting_original and owner.join_owner is None and not owner.join_pending
            assert f.held_work.item[1] == f.trigger and f.held_work.invocation is None
            selections.append(owner)
            return owner
        assert owner and owner.selecting_original and not owner.join_pending
        selections.append(owner)
        return owner

    def retain_producer(owner: Any) -> None:
        # Only the already-retired producer is back in the two registries.
        work = f.retired_child
        assert work.item[1] in owner.return_custody.keys and work.task.done()
        with queue._native_lock, f.org._native_task_lock:
            assert work not in queue._native_work and work not in f.org._native_task_users
            late.enter_context(patch.object(queue, '_native_work', {*queue._native_work, work}))
            late.enter_context(patch.object(f.org, '_native_task_users', {*f.org._native_task_users, work}))
        print('CUSTODY retained after clean comparison', f.mode, work.item[1], flush=True)

    f.retain_producer = retain_producer

    def deciding(orch: Any, task: Any, **kwargs: Any) -> bool:
        owner = kwargs.get('invocation')
        stage = getattr(active, 'stage', None)
        if task.id != f.parent or not works or not owner:
            return eligible_now(orch, task, **kwargs)
        if stage:
            if pair == 'claim' and stage == 'claim':
                assert owner.commit_entered and prices[-1] == 'claim' and reservations == [owner]
                committed, = _watermark(f)['journal']
                assert committed['id'] == owner.identity and committed['phase'] == 'prepared'
                _move_feedback(f, writer=True)
            result = eligible_now(orch, task, **kwargs)
            if pair and stage.removeprefix('tagged-') == pair:
                assert not result and f.pair_losses == [f.expected_loss]
            if f.gate in ('late-prepare', 'late-claim', 'late-stop') and stage == (
                    'claim' if f.gate == 'late-claim' else 'prepare'):
                assert result and f.custody_reads[-1] == stage and not sequence
                assert f.db._lock._is_owned() and f.conn.in_transaction
                sequence.append('clean')
                if f.gate == 'late-stop':
                    queue.close_admission()
                    assert queue._stopping
                else:
                    # A retained-registration fault after the complete good
                    # read, before the first action. Real loop entry is cut
                    # separately by live-retry, tagged-stale and tagged-put.
                    assert f.retired_child.item[1] == (f.fourth if f.prior in PRIOR_REPEAT
                                                       else f.middle if f.prior in PRIOR_MIDDLE and f.gate == 'late-prepare'
                                                       else f.triggers[0] if f.prior in PRIOR_CLEARS
                                                       else f.sibling if feedback else f.trigger)
                    retain_producer(owner)
                sequence.append('changed')
            return result
        assert not kwargs.get('manager') and not owner.commit_entered
        if selections:
            assert owner is selections[0] is works[0].selected and owner.join_owner
        dispatches.append(owner)
        with scope('recheck' if selections else 'run-step', owner):
            if pair == 'select':
                assert not tagged
                _move_feedback(f)
            result = eligible_now(orch, task, **kwargs)
            if pair:
                assert result == (pair != 'select')
            return result

    @contextmanager
    def manager(owner: Any):
        with view(owner) as evidence:
            if owner.task.id != f.parent or not works:
                yield evidence
                return
            assert evidence and not f.db._lock._is_owned()
            roster.owner = owner
            try:
                yield evidence
            finally:
                roster.owner = None

    def staging(owner: Any) -> None:
        if owner.task.id != f.parent or not works:
            return prepare(owner)
        assert dispatches == [owner] and not f.db._lock._is_owned()
        prepared.append(owner)
        if pair == 'prepare':
            assert f.custody_reads[-1] == 'run-step' and not owner.journal_entered
            _move_feedback(f)
        if f.gate == 'tagged-stale':
            delivery = owner.metadata['ordinary_return']
            assert not moves.gate._is_owned() and not queue._admission_lock._is_owned()
            asyncio.run_coroutine_threadsafe(_register_held(f, f.older), loop).result(timeout=10)
            with f.db._lock:
                current = f.db.get_task(f.parent)
                assert fingerprint(current) == fingerprint(owner.task)
                assert current.revision_count == owner.task.revision_count
                assert store.row_uncommitted(f.parent)['generation'] == delivery.identity[12]
                assert f.held_work.invocation is None
            print('CUSTODY old child only, unchanged generation, revision and fingerprint', f.mode, flush=True)
        with late, scope('tagged-prepare' if tagged else 'prepare', owner):
            return prepare(owner)

    def committing(owner: Any, ctx: Any = None) -> bool:
        if owner.task.id != f.parent or not works:
            return commit(owner, ctx)
        assert prepared == [owner] and owner.prepare_complete
        with late, scope('claim', owner):
            if f.gate == 'late-claim':
                before = fingerprint(f.db.get_task(f.parent)), owner.task.revision_count, owner.admission_generation
                method = f.db._try_claim_for_step_uncommitted
                with patch.object(f.db, '_try_claim_for_step_uncommitted', wraps=method) as calls:
                    try:
                        return commit(owner, ctx)
                    finally:
                        current = f.db.get_task(f.parent)
                        with closing(_reader(f)) as peer:
                            generation, = peer.execute('SELECT generation FROM task_pause_controls WHERE root_task_id=?',
                                                       (f.parent,)).fetchone()
                        assert before == (fingerprint(current), current.revision_count, (f.parent, generation))
                        calls.assert_not_called()
                        print('CUSTODY late parent loss, zero DB entries', f.mode, flush=True)
            return commit(owner, ctx)

    @contextmanager
    def refusing(owner: Any, prepared: bool, expected: Any = None):
        if owner.task.id != f.parent or not works:
            with refusal_view(owner, prepared, expected) as check:
                yield check
            return
        with late, scope('failure' if expected else 'debit', owner), refusal_view(owner, prepared, expected) as check:
            yield check

    def delivery(task_id: str, **kwargs: Any) -> tuple:
        if (not tagged or task_id != f.parent or getattr(f, 'step', None) != 4 + int(f.prior in PRIOR_REPEAT)
                or not kwargs.get('child_id')):
            return publish(task_id, **kwargs)
        assert kwargs['child_id'] == f.children[0] and not works
        with scope('tagged-select', None):
            value = publish(task_id, **kwargs)
        assert not value[0] and value[1] and not value[1].repair
        f.published = value[1]
        return value

    def place(bound: Any, callback: Any, outcomes: Any) -> None:
        if not hasattr(f, 'published') or hasattr(f, 'put_order'):
            return on_loop(bound, callback, outcomes)
        assert loop is bound is queue._publication_loop and threading.get_ident() != loop_thread
        assert f.custody_reads == ['tagged-select'] and not works
        f.put_order = []
        key = f.retired_child.item[1] if feedback else f.older if f.gate == 'tagged-put-conflict' else other[1]

        def enter() -> None:
            # FIFO on the publication loop. Registration completes before
            # the callback starts, without waiting inside either operation.
            assert not queue._admission_lock._is_owned()
            _submit_held(f, key)
            f.put_order.append('registered')

        def observed() -> None:
            assert f.put_order == ['registered']
            assert ('scratch', f.parent) in queue._admission_reservations
            assert f.held_work in queue._native_work and f.held_work in f.org._native_task_users
            assert f.held_work.item[1] == key and not f.held_work.invocation
            f.put_order.append('callback')
            callback()
            print('CUSTODY tagged callback', f.mode, key, f.put_order, flush=True)

        loop.call_soon_threadsafe(enter)
        on_loop(bound, observed, outcomes)

    def pricing(row: dict, **kwargs: Any) -> Any:
        if prepared:
            entry = next((e for e in row['journal']['entries'] if e['id'] == prepared[0].identity), None)
            if entry:
                owner = prepared[0]
                assert entry['session_id'] == owner.session_id and f.conn.in_transaction
                if kwargs.get('shrinking'):
                    kind = 'save'
                elif upgrade := kwargs.get('upgrade'):
                    key = owner.identity, owner.session_id
                    if owner.admitted:
                        assert owner.attempt_committed and 'cleanup' in entry['context']
                        assert upgrade == {key: (owner.codex_original, False, True)}
                        kind = 'launch'
                    else:
                        assert getattr(active, 'stage', None) == 'claim' and owner.commit_entered
                        assert upgrade == {key: (owner.codex_original, owner.reclaim_enabled, False)}
                        kind = 'claim'
                elif entry['retry']:
                    assert entry['retry']['ordinal'] == 0 and not owner.commit_entered
                    kind = 'ordinal-zero'
                else:
                    kind = 'initial'
                prices.append(kind)
                if kind == 'initial':
                    assert f.conn.in_transaction and not prepared[0].reserve_entered
                    print('CUSTODY initial price', f.mode, f.custody_reads, flush=True)
        return price(row, **kwargs)

    def reserving(owner: Any) -> Any:
        if owner.task.id == f.parent and works:
            assert prepared == [owner] and f.db._lock._is_owned() and f.conn.in_transaction
            reservations.append(owner)
        return reserve(owner)

    late = ExitStack()
    async with AsyncExitStack() as stack:
        f.worker_stack = stack
        if f.gate.startswith('tagged-put-'):
            stack.enter_context(patch.object(queue, '_publish_on_loop', place))
        for obj, attr, wrapped in (
            (f.org, '_acquire_native_task', entering), (f.org, '_release_native_task', leaving),
            (queue, '_submit', submitted), (Dispatcher, 'select_join', selected), (_Dispatch, 'retired_custody', sampled),
            (task_pause, 'eligible', deciding), (TaskInvocation, '_prepare', staging),
            (TaskInvocation, '_manager_view', manager), (TaskInvocation, '_commit_local', committing),
            (launch_refusals, '_refusal_owner', refusing), (bridge, 'ordinary_delivery', delivery),
            (store, 'price_uncommitted', pricing), (moves, 'reserve_task_uncommitted', reserving),
        ):
            stack.enter_context(patch.object(obj, attr, wrapped))
        try:
            yield
        finally:
            release.set()
            if rival.ident is not None:
                await asyncio.to_thread(rival.join, 5)
                assert not rival.is_alive()
            if hasattr(f, 'held_work'):
                f.allow_work.set()
                await asyncio.wait_for(asyncio.shield(f.held_work.task), 20)
            for work in works:
                if work.failures:
                    f.retained_failure = work
            print('CUSTODY outcome', f.mode, sequence, f.custody_reads, prices, len(reservations), flush=True)
    assert f.retired_child in transitions and f.retired_child.tick_returned
    for item, edges in transitions.items():
        assert item.task.done()
        if item.failures:
            assert edges == ['attachment', 'both'] and item is f.retained_failure
            assert item in queue._native_work and item in f.org._native_task_users
        else:
            assert edges == ['attachment', 'both', 'removing']
            assert item not in queue._native_work and item not in f.org._native_task_users
    print('CUSTODY real registration pairs', f.mode, len(transitions), flush=True)
    if f.gate == 'tagged-put-conflict':
        assert f.put_order == ['registered', 'callback']
        assert not works and not prepared and not dispatches and not prices and not reservations
        return
    if pair:
        assert f.pair_losses == [f.expected_loss] and f.actions == ['done']
        if f.prior == 'retry-proposal':
            assert f.foreign_result == f.fault_cells[0][1]
        if f.prior == 'middle-wait':
            assert f.bad_outcome == f.y_resume == f.fault_cells[0][1]
        if pair != 'claim':
            _move_feedback(f, restore=True)
        if works:
            _no_entry(f, *f.before_veto)
        with closing(_reader(f)) as peer:
            _check_fault(f, peer, False)
            original = f.pair_events, f.pair_rows
            _prior_feedback_rows(f, peer)
            assert (f.pair_events, f.pair_rows) == original
            assert peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? AND action='fanout_join'",
                                (f.parent,)).fetchall() == [f.saved_join]
            assert not peer.execute("SELECT 1 FROM audit_log WHERE task_id=? AND "
                                    "action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'",
                                    (f.parent,)).fetchone()
        if pair == 'claim':
            owner, = prepared
            assert owner.prepare_complete and owner.commit_entered and reservations == [owner]
            assert [p for p in prices if p != 'save'] == ['initial', 'ordinal-zero', 'claim']
        else:
            assert not prices and not reservations and not any(o.journal_entered for o in prepared)
        assert len(prepared) == int(pair != 'select')
        assert len(works) == len(dispatches) == int(not (tagged and pair == 'select'))
        assert all(w.tick_returned and not w.failures for w in works)
        assert not any(o.admitted or o.launch_observed or o.attempt_committed for o in dispatches)
        assert len(f.atomic_turns) == f.step - 3 and f.puts.count(f.parent) == f.takes.count(f.parent) == f.step + len(works)
        assert len(f.deliveries) == int(f.prior in PRIOR_REPEAT) + int(tagged and pair != 'select')
        print('HISTORY restored after veto', f.mode, 'takes', len(works), 'prices', prices, flush=True)
        return
    if f.gate == 'tagged-put-other':
        assert f.put_order == ['registered', 'callback', 'put']
    work, = works
    if f.gate in ('late-debit', 'late-failure'):
        owner, = prepared
        assert work is f.retained_failure and work.tick_returned and work.task.done()
        assert reservations == dispatches == [owner] and [p for p in prices if p != 'save'] == ['initial']
        assert owner.prepare_complete and not owner.commit_entered and not owner.attempt_committed
        return
    if f.gate == 'live-retry':
        assert selections == [work.selected] and f.custody_reads == ['select']
        assert not prepared and not dispatches and not prices and not reservations
        assert work.run is None and work.task.done() and not work.failures
        assert f.held_work.task.done() and not f.held_work.failures and f.held_work.invocation is None
        print('CUSTODY still registered retry denied sole original', f.mode, flush=True)
        return
    owner, = prepared
    assert dispatches == [owner] and work.tick_returned and not work.failures and work.task.done()
    assert work not in f.org._native_task_users and work not in queue._native_work
    if f.gate in ('late-prepare', 'late-claim', 'late-stop'):
        assert sequence == ['clean', 'changed'] and not owner.admitted and not owner.attempt_committed
        assert owner.return_reason == 'producer' and not owner.launch_observed
        if f.gate == 'late-claim':
            assert owner.commit_entered and prices.count('initial') == 1 and reservations == [owner]
            if feedback:
                assert prices.count('claim') == 1 and owner.prepare_complete
        else:
            assert not owner.journal_entered and not prices and not reservations
        print('CUSTODY lost between proof and action', f.mode, f.custody_reads, flush=True)
        return
    if f.gate in ('select', 'recheck'):
        assert selections == [owner] and owner is work.selected and owner.join_owner and not owner.join_owner[2]
        assert f.custody_reads[:2] == ['select', 'recheck']
    else:
        assert not selections
    if f.gate not in ('thread', 'peer', 'tagged-stale') and not f.gate.startswith('tagged-put-'):
        assert sequence == ['held', 'read', 'released'] and other not in queue._admission_reservations
    if tagged:
        assert f.deliveries == [f.published] and owner.metadata['ordinary_return'] is f.published
        assert 'tagged-prepare' in f.custody_reads
    if f.gate == 'tagged-stale':
        assert not prices and not reservations and not owner.journal_entered
        assert not owner.prepare_complete and not owner.commit_entered and not owner.admitted
    elif f.loss == 'none':
        assert [p for p in prices if p != 'save'] == ['initial', 'ordinal-zero', 'claim', 'launch']
        assert 'save' in prices and reservations == [owner]
        assert owner.admitted and owner.session_id == f.entries[-1][2] and work.invocation is owner
        assert 'claim' in f.custody_reads and not _unread(f)


async def _retry_target(f: Any) -> None:
    """Run a different root across feedback, or finish another root's leaf before the action."""
    from runtime.models import TaskRecord

    def create(agent: str, parent: str | None = None) -> str:
        return f.db.insert_task_with_attachments(lambda: TaskRecord(
            id=f.db.next_task_id(), assigned_agent=agent, team='engineering', brief='Independent work',
            task_type='subtask' if parent else 'task', parent_task_id=parent), [], MANAGER, attributes={}).id

    earlier = f.prior == 'retry-earlier'
    async with f.org.db_lock:
        parent = create(MANAGER) if earlier else None
        f.target = create('s3_alt', parent)
    f.target_live, f.target_release = asyncio.Event(), threading.Event()
    f.queue.enqueue('scratch', f.target)
    if earlier:
        await _without_callback(f, f.target)
        failed = f.db.get_task(f.target)
        assert failed.status == 'failed' and not f.queue._queue.qsize()
        # A pending independent parent would be real work for the idle sweep.
        assert f.db.get_task(parent).status == 'pending'
        reply = await f.client.post(API + '/' + parent + '/cancel', headers=f.auth,
                                    json=dict(rationale='Independent parent', cascade=False))
        assert reply.status_code == 200 and f.db.get_task(parent).status == 'cancelled'
        assert f.db.get_task(f.target) == failed and not f.queue._queue.qsize()
    else:
        f.permits.release()
        await asyncio.wait_for(f.target_live.wait(), 15)
        assert f.db.get_task(f.target).status == 'in_progress'


def _retry_rejection(f: Any) -> str:
    if f.prior in ('retry-next', 'retry-missing', 'retry-repeat', 'retry-repeat-missing'):
        return 'retry_not_found'
    return 'no_verified_supersession' if f.prior == 'retry-earlier' else 'retry_not_failed'


def _retry_history(f: Any, peer: sqlite3.Connection, applied: int, feedback: int) -> None:
    from runtime.infrastructure.db.tasks import InvalidLineage

    earlier = f.prior == 'retry-earlier'
    local = f.prior in ('retry-self', 'retry-fanout')
    key = f.sibling if local else f.target
    if f.prior in PRIOR_LOOKUPS:
        assert f.spawn_id < applied < feedback
        present = f.prior.endswith('-carrier')
        assert f.retry_checks == [(key, 's3_alt', 'completed' if present else None, _retry_rejection(f))]
        if present:
            assert key == f.carrier and not f.db.get_task(key).current_session_id
        if not f.children:
            assert [k for k, in peer.execute('SELECT id FROM tasks ORDER BY rowid')] == f.before_ids
        else:
            assert f.db.verify_retry_link(f.sibling, 's3_alt', key) == InvalidLineage(
                'retry_not_found' if f.prior.endswith('-missing') else 'retry_not_failed')
        return
    if not local:
        target = f.db.get_task(key)
        assert target.status == 'failed' and target.completed_at and target.note == 'agent session failed (rc=7)'
        assert target.assigned_agent == 's3_alt' and target.orchestration_step_count == 1
        _feedback_released(f, target.current_session_id)
        stored = peer.execute('SELECT id,agent,session_id,status,decision_json FROM task_results WHERE task_id=?',
                              (key,)).fetchall()
        if f.prior in PRIOR_SAVED:
            (pid, agent, sid, raw_status, raw), = stored
            assert (agent, sid, raw_status) == ('s3_alt', target.current_session_id, 'completed')
            assert [e for e in f.entries if e[1] == key] == [('external', key, sid, pid)]
            assert pid > f.feedback_writes[0]
            expected = f.x_post['decision']
            assert json.loads(raw) == expected and f.decoded_x == (sid, expected['action'])
            assert peer.execute('SELECT confidence_score,output_summary,verdict,waiting_on_job_ids '
                                'FROM task_results WHERE id=?', (pid,)).fetchone() == (80, 'Private return', None, None)
            assert not peer.execute('SELECT 1 FROM workflow_seq_consumption_receipts WHERE result_id=?', (pid,)).fetchone()
            assert not peer.execute('SELECT 1 FROM authority_policy_v2_attempts WHERE result_id=?', (pid,)).fetchone()
            assert not peer.execute('SELECT 1 FROM authority_policy_v2_session_bindings WHERE root_task_id=?',
                                    (key,)).fetchone()
            assert target.active_chain is target.active_fanout is target.block_kind is target.blocked_on_job_ids is None
            assert target.revision_count == 0 and not peer.execute('SELECT 1 FROM jobs WHERE task_id=?', (key,)).fetchone()
            assert not peer.execute('SELECT 1 FROM authority_policy_v2_root_dispatch WHERE root_task_id=?', (key,)).fetchone()
            print('HISTORY stored, unapplied', key, sid, pid, expected, flush=True)
            assert not any(c.args[1] == key or c.kwargs['result_row_id'] == pid for c in f.consume.call_args_list)
            assert not f.db.get_children(key) and f.takes.count(key) == f.puts.count(key) == 1
        else:
            assert not stored
        assert not peer.execute('SELECT 1 FROM task_completion_recoveries WHERE task_id=?', (key,)).fetchone()
        audits = f.db.get_audit_logs(key)
        start, = [e for e in audits if e['action'] == 'session_start']
        end, = [e for e in audits if e['action'] == 'session_end']
        assert start['agent'] == end['agent'] == 's3_alt' and 'session_id' not in end['payload']
        assert start['payload']['session_id'] == target.current_session_id
        assert not any(e['action'] in ('completion_report', 'orchestration_step') for e in audits)
        assert start['payload']['invocation_purpose'] == ('worker_execution' if earlier else 'manager_decision')
        if earlier:
            proof, = [e for e in audits if e['action'] == 'review_verdict']
            assert target.parent_task_id and target.parent_task_id != f.sibling and target.task_type == 'subtask'
            assert start['id'] < end['id'] < proof['id'] < applied
            assert proof['agent'] == MANAGER and proof['payload'] == dict(
                verdict='rejected', feedback=target.note, reviewed_agent='s3_alt')
        else:
            assert not target.parent_task_id and start['id'] < applied < feedback < end['id']
    initial = 'no_verified_supersession' if earlier else 'retry_not_failed'
    now = 'retry_agent_mismatch' if local else 'no_verified_supersession'
    assert f.retry_checks == [(key, 's3_alt', 'failed' if earlier else 'in_progress', initial)]
    assert f.db.verify_retry_link(f.sibling, 's3_alt', key) == InvalidLineage(now)
    if f.prior == 'retry-fanout':
        assert f.db.verify_retry_link(f.sibling, 's3_review', f.parent) == InvalidLineage('retry_not_failed')
    print('HISTORY retry', f.mode, key, initial, 'now', now, flush=True)


async def _wait_post(f: Any, body: dict, step: int) -> None:
    """Only synthetic job records in this group's private database. No script submission."""
    from runtime.models import JobRecord, JobStatus

    def job(key: str, owner: str, status: str) -> None:
        f.db.insert_job(JobRecord(id=key, task_id=owner, agent_name=MANAGER, interpreter='bash',
            created_at=datetime.now(timezone.utc).isoformat(), title='private', rationale='wait',
            script_text='true', status=status))

    ids = [f'JOB-{step}0{i}' for i in (1, 2, 3)]
    body.update(status='blocked', confidence=63, output_summary='Job wait',
                waiting_on_job_ids=[ids[2], ids[0], ids[1], ids[0]])
    if step == 1:
        job('JOB-901', f.parent, 'completed')
        if f.prior == 'wait-delayed':
            job('JOB-903', f.sibling, 'completed')
        for key, status, code in (('JOB-901', 400, 'job_not_owned_by_task'), ('JOB-902', 404, 'job_not_found')):
            response = await f.client.post(f'{API}/{f.sibling}/completion', headers=f.auth,
                                           json=dict(body, waiting_on_job_ids=[key]))
            assert response.status_code == status and response.json()['detail']['code'] == code
            assert not f.db.get_latest_completion_report(f.sibling)
    job(ids[0], f.sibling, 'running')
    job(ids[1], f.sibling, 'running')
    job(ids[2], f.sibling, 'rejected')
    notify = f.variant == 'plain-prior-stop' or step == 2
    f.db.transition_job_to_terminal(ids[1], status=JobStatus.FAILED, exit_code=None, duration_ms=1,
        finished_at=datetime.now(timezone.utc).isoformat(), stdout_head=None, stderr_head=None, reason='timeout')
    if not notify and f.prior != 'wait-delayed':
        _complete_job(f, ids[0])
    f.wait_posts.append(json.loads(json.dumps(body)))


def _complete_job(f: Any, job: str) -> None:
    from runtime.models import JobStatus
    f.db.transition_job_to_terminal(job, status=JobStatus.COMPLETED, exit_code=0, duration_ms=1,
        finished_at=datetime.now(timezone.utc).isoformat(), stdout_head=None, stderr_head=None)


def _resume_payload(f: Any, step: int) -> dict:
    if f.prior == 'middle-wait':
        assert step == 1
        return dict(blocking_job_ids=['JOB-999'], job_outcomes={'JOB-999': 'completed'},
                    trigger='block_submit', triggering_job_id=None)
    a, b, c = ids = sorted(set(f.wait_posts[step - 1]['waiting_on_job_ids']))
    notify = f.variant == 'plain-prior-stop' or step == 2
    if f.prior == 'wait-delayed':
        notify = step == 2
    cause = 'JOB-101' if f.prior == 'wait-delayed' else a
    return dict(blocking_job_ids=ids, job_outcomes={a: 'completed', b: 'failed', c: 'rejected'},
                trigger='job_terminal' if notify else 'block_submit', triggering_job_id=cause if notify else None)


def _wait_input(f: Any, prompt: str, sid: str) -> None:
    step = f.db.get_task(f.sibling).orchestration_step_count
    header = '=== BLOCKED-JOBS-RESULTS (system) ==='
    if not 2 <= step <= PRIOR_WAITS[f.prior] + 1:
        assert header not in prompt
        return
    payload = _resume_payload(f, step - 1)
    ids = payload['blocking_job_ids']
    lines = [header, f"You self-blocked on {', '.join(ids)}. They are now terminal:", '']
    for job, outcome in zip(ids, ('completed (exit 0)', 'failed (timeout)', 'rejected'), strict=True):
        lines.extend([f'  {job}  {outcome}', f'          → happyranch jobs show {job}',
                      f'          → happyranch jobs output {job}'])
    lines.extend(['', 'Re-read your task brief; decide whether to proceed, retry, or escalate.',
                  '======================================'])
    assert prompt.count(header) == 1 and '\n'.join('    ' + line for line in lines) in prompt
    assert all(job not in prompt for p in f.wait_posts[:step - 2] for job in p['waiting_on_job_ids'])
    owner, = [c for c in f.commits if c.session_id == sid]
    assert owner.admitted and owner.attempt_committed and owner.task.id == f.sibling
    assert f.handles[sid].poll() is None and f.org.sessions.get_by_session(sid) == (f.sibling, MANAGER)
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        assert not peer.execute('SELECT 1 FROM task_results WHERE session_id=?', (sid,)).fetchone()
        assert peer.execute('SELECT block_kind IS NULL,blocked_on_job_ids IS NULL,blocked_on_job_ids,'
                            'current_session_id FROM tasks WHERE id=?', (f.sibling,)).fetchone() == (
            1, int(not f.old_wait), json.dumps(ids) if f.old_wait else None, sid)
        receipt, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='task_resumed_from_jobs' "
                                "ORDER BY id DESC LIMIT 1", (f.sibling,)).fetchone()
        _wait_journal(f, peer, owner, receipt)
    print('HISTORY resumed input', step, sid, ids, flush=True)


async def _take_notice(f: Any, job: str) -> None:
    from runtime.daemon.jobs_runner import fire_resume_check_for_job

    assert sum(not t.done() for t in f.queue._worker_tasks) >= 2
    assert not f.queue._queue.qsize() and f.db.get_job_status(job) == 'running'
    _complete_job(f, job)
    fire_resume_check_for_job(f.org, job)
    item, = list(f.queue._queue._queue)
    assert item == ('scratch', f.sibling, dict(trigger='job_terminal', triggering_job_id=job))
    f.permits.release()
    await asyncio.wait_for(f.arrived[job].wait(), 10)
    work = f.notices[job]
    assert work.item is item and work in f.queue._native_work and work in f.org._native_task_users
    assert not work.invocation and not f.queue._pending_counts
    print('HISTORY terminal notice taken', job, 'before dispatch', flush=True)


async def _inert_notice(f: Any, sid: str) -> None:
    # Release B only inside the provider for the turn won by A, before POST.
    winner, other = (f.notices[k] for k in ('JOB-101', 'JOB-201'))
    assert winner.invocation.session_id == sid and not other.invocation
    assert winner.item[2] == dict(trigger='job_terminal', triggering_job_id='JOB-101')
    task = f.db.get_task(f.sibling)
    assert task.current_session_id == sid and task.block_kind is None and task.orchestration_step_count == 3
    before = _watermark(f), _attempts(f), list(f.entries)
    f.resume_notice['JOB-201'].set()
    await asyncio.wait_for(f.inert.wait(), 10)
    assert other.task.done() and other.run.done() and not other.failures and not other.invocation
    assert other not in f.queue._native_work and other not in f.org._native_task_users
    assert before == (_watermark(f), _attempts(f), f.entries)
    assert f.handles[sid].poll() is None and not f.queue._pending_counts
    with closing(_reader(f)) as peer:
        assert peer.execute("SELECT count(*) FROM audit_log WHERE task_id=? AND action='task_resumed_from_jobs'",
                            (f.sibling,)).fetchone() == (2,)
        assert not peer.execute('SELECT 1 FROM task_results WHERE session_id=?', (sid,)).fetchone()
    print('HISTORY B inert before POST', sid, flush=True)


def _feedback_parked(f: Any, step: int, sid: str) -> None:
    from runtime.daemon.jobs_runner import fire_resume_check_for_job
    key = f.sibling
    payload = _resume_payload(f, step)
    ids = payload['blocking_job_ids']
    parked = f.db.get_task(key)
    assert (parked.status, parked.block_kind, parked.note, parked.current_session_id,
            parked.orchestration_step_count) == ('in_progress', 'blocked_on_job', 'Job wait', sid, step)
    assert json.loads(parked.blocked_on_job_ids) == ids
    assert f.parked_steps == list(range(1, step + 1))
    with closing(_reader(f)) as peer:
        assert peer.execute("SELECT count(*) FROM audit_log WHERE task_id=? AND action='task_blocked_on_jobs'",
                            (key,)).fetchone() == (step,)
    if f.prior == 'wait-delayed' and step == 2:
        assert f.db.get_job_status(ids[0]) == 'running' and not f.queue._queue.qsize()
        assert f.takes.count(key) == f.puts.count(key) == 3
        return
    if payload['trigger'] == 'job_terminal':
        assert f.db.get_job_status(ids[0]) == 'running' and not f.queue._queue.qsize()
        if f.phase == 'park-b' and step == 2:
            assert not f.queue._pending_counts and f.takes == f.puts
            return
        _complete_job(f, ids[0])
        fire_resume_check_for_job(f.org, ids[0])
    assert f.db.get_task(key) == parked
    assert list(f.queue._queue._queue) == [('scratch', key, dict(
        trigger=payload['trigger'], triggering_job_id=payload['triggering_job_id']))]
    taken = step + int(f.prior == 'wait-delayed')
    assert f.takes.count(key) == taken and f.puts.count(key) == taken + 1
    print('HISTORY parked', step, payload, flush=True)


def _wait_journal(f: Any, conn: sqlite3.Connection, owner: Any, receipt: int) -> None:
    generation, raw = conn.execute('SELECT generation,admission_journal_json FROM task_pause_controls '
                                   'WHERE root_task_id=?', (f.parent,)).fetchone()
    entry, = [e for e in json.loads(raw)['entries'] if e['id'] == owner.identity]
    assert entry['context']['audit_ids'] == [receipt] and entry['generation'] == generation
    assert owner.admission_generation == (f.parent, generation)
    worker = f.prior == 'middle-wait'
    key = f.middle if worker else f.sibling
    assert (entry['task_id'], entry['session_id'], entry['owner']) == (key, owner.session_id, 'ordinary')
    retained = json.dumps(_resume_payload(f, owner.task.orchestration_step_count)['blocking_job_ids']) if f.old_wait else None
    assert tuple(conn.execute('SELECT block_kind,blocked_on_job_ids,current_session_id FROM tasks WHERE id=?',
                              (key,)).fetchone()) == (None, retained, owner.session_id)
    assert entry['phase'] in ('possible_launch', 'action_started', 'running')
    assert conn.execute('SELECT count(*) FROM authority_policy_v2_session_bindings WHERE root_task_id=? '
                        'AND manager_agent=? AND manager_session_id=?',
                        (key, WORKER if worker else MANAGER, owner.session_id)).fetchone()[0] == int(not worker)
    start, = conn.execute("SELECT id FROM audit_log WHERE task_id=? AND action='session_start' "
                          "AND json_extract(payload,'$.session_id')=?", (key, owner.session_id)).fetchall()
    assert start[0] > receipt


def _observe_wait_claim(stack: ExitStack, f: Any) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation

    commit = TaskInvocation._commit_local

    def committing(owner: Any, ctx: Any = None) -> bool:
        task = owner.task
        worker = f.prior == 'middle-wait'
        if task.id != getattr(f, 'middle' if worker else 'sibling', None) or task.block_kind != 'blocked_on_job' or owner.admitted:
            return commit(owner, ctx)
        key, step = task.id, task.orchestration_step_count
        payload = _resume_payload(f, step)
        if worker:
            assert step == 1 and task.current_session_id == f.y_post['session_id']
            assert owner.metadata['trigger'] == 'block_submit' and owner.metadata.get('triggering_job_id') is None
        claim = f.db._try_claim_for_step_uncommitted
        save = owner.store.save_journal_uncommitted
        receipt_ids = []
        saved = []

        def entering(*args: Any, **kwargs: Any) -> bool:
            assert args == (key, 'in_progress', 'blocked_on_job', step + 1)
            assert kwargs['expected'] is task and kwargs['metadata'] is owner.metadata
            assert f.conn.in_transaction and f.db._lock._is_owned() and owner.return_current()
            ids = kwargs['audit_ids']
            assert ids == [] and f.db.ordinary_wait_outcomes(task) == payload['job_outcomes']
            lose = f.phase == 'job-loss' and step == 2
            if lose:
                # A real queue tick may have committed since the invocation
                # read. Bind both images before checking the losing write.
                assert task in f.wait_snapshots
                locked = f.wait_snapshots[-1]
                assert f.db.get_task(key) == locked
                with closing(f.conn.execute("UPDATE jobs SET status='running' WHERE id=? AND status='completed'",
                                            (payload['blocking_job_ids'][0],))) as changed:
                    assert changed.rowcount == 1
                assert f.db.get_job_status('JOB-201') == 'running'
                with closing(_reader(f)) as peer:
                    assert peer.execute("SELECT status FROM jobs WHERE id='JOB-201'").fetchone() == ('completed',)
            won = claim(*args, **kwargs)
            if lose:
                assert not won and not ids and not hasattr(f, 'job_loser')
                assert f.db.get_task(key) == locked and f.db.get_job_status('JOB-201') == 'running'
                f.job_loser = owner
                return False
            assert won
            receipt, = ids
            assert tuple(f.conn.execute('SELECT block_kind IS NULL,blocked_on_job_ids IS NULL,'
                'current_session_id IS NULL,orchestration_step_count FROM tasks WHERE id=?', (key,)).fetchone()
                ) == (1, 1, 1, step + 1)
            assert not f.conn.execute('SELECT 1 FROM authority_policy_v2_session_bindings WHERE manager_session_id=?',
                                      (owner.session_id,)).fetchone()
            assert not f.conn.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action='session_start' "
                                      "AND id>?", (key, receipt)).fetchone()
            raw, = f.conn.execute("SELECT payload FROM audit_log WHERE task_id=? AND id=? AND "
                                  "action='task_resumed_from_jobs'", (key, receipt)).fetchone()
            assert json.loads(raw) == payload
            receipt_ids.append(ids)
            return True

        def saving(row: dict) -> None:
            save(row)
            ids, = receipt_ids
            assert owner._entry(row)['context']['audit_ids'] is ids
            receipt, = ids
            _wait_journal(f, f.conn, owner, receipt)
            if worker:
                with closing(_reader(f)) as peer:
                    assert peer.execute('SELECT block_kind,blocked_on_job_ids,current_session_id,orchestration_step_count '
                        'FROM tasks WHERE id=?', (key,)).fetchone() == (
                            'blocked_on_job', json.dumps(['JOB-999']), task.current_session_id, 1)
                    assert not peer.execute('SELECT 1 FROM audit_log WHERE id=?', (receipt,)).fetchone()
                f.y_resume = receipt
            saved.append(receipt)

        with patch.object(f.db, '_try_claim_for_step_uncommitted', entering), \
                patch.object(owner.store, 'save_journal_uncommitted', saving):
            result = commit(owner, ctx)
        assert result
        receipt, = saved
        with closing(_reader(f)) as peer:
            _wait_journal(f, peer, owner, receipt)
        print('HISTORY resume writer and journal', key, step, owner.session_id, receipt, flush=True)
        return result

    stack.enter_context(patch.object(TaskInvocation, '_commit_local', committing))


def _observe_feedback(stack: ExitStack, f: Any) -> None:
    """Watch real writes and submissions. A separate WAL reader still sees the preceding owner."""
    from dataclasses import replace
    from runtime.infrastructure.db.tasks import LostClaim
    from runtime.orchestrator.ordinary_return import _Dispatch
    from runtime.orchestrator.task_pause import TaskInvocation

    f.feedback_writes, f.atomic_turns, f.producers, f.pair_losses = [], [], [], []
    write, admit = f.db._retry_feedback_uncommitted, f.db.admit_retry_feedback
    submit, business = f.queue._submit, TaskInvocation._business_uncommitted
    display = _Dispatch.join_display
    f.retry_checks, f.parked_steps = [], []
    f.old_wait = f.phase in ('old-join', 'park-b')
    if (f.prior in PRIOR_WAITS or f.prior == 'middle-wait') and not f.old_wait:
        _observe_wait_claim(stack, f)
    if f.prior == 'wait-delayed':
        loop = asyncio.get_running_loop()
        f.notices, f.inert = {}, asyncio.Event()
        f.arrived = {job: asyncio.Event() for job in ('JOB-101', 'JOB-201')}
        f.resume_notice = {job: threading.Event() for job in f.arrived}
        for gate in f.resume_notice.values():
            stack.callback(gate.set)
    check = run_step._check_retry_link_required
    park = f.db.try_park_on_jobs
    if f.prior in PRIOR_SAVED:
        read = f.org.orchestrator._read_completion_from_db

        def decoded(task_id: str, agent: str, session_id: str) -> Any:
            result = read(task_id, agent, session_id)
            if task_id == getattr(f, 'target', None):
                assert not hasattr(f, 'decoded_x') and agent == 's3_alt'
                assert any(e['action'] == 'session_end' for e in f.db.get_audit_logs(task_id))
                from runtime.models import CompletionReport
                assert session_id == f.x_post['session_id']
                assert result == CompletionReport(task_id=task_id, **{k: v for k, v in f.x_post.items() if k != 'session_id'})
                f.decoded_x = session_id, result.decision.action
            return result

        stack.enter_context(patch.object(f.org.orchestrator, '_read_completion_from_db', decoded))

    def checking(orch: Any, key: str, *, target_agent: str, revisit_of_task_id: str | None) -> str | None:
        reason = check(orch, key, target_agent=target_agent, revisit_of_task_id=revisit_of_task_id)
        if f.prior.startswith('retry-') and key == getattr(f, 'sibling', None):
            target = f.db.get_task(revisit_of_task_id)
            state = target.status if target else None
            code = _retry_rejection(f)
            assert reason == (f"FAILED child retry for {target_agent!r}: {code} "
                              "(revisit_of_task_id required and must identify a valid failed predecessor)")
            f.retry_checks.append((revisit_of_task_id, target_agent, state, code))
        return reason

    def parking(claim: Any, **kwargs: Any) -> bool:
        worker = f.prior == 'middle-wait'
        if claim.task_id != getattr(f, 'middle' if worker else 'sibling', None):
            return park(claim, **kwargs)
        key = claim.task_id
        assert claim.current_session_id == (f.y_post if worker else f.wait_posts[-1])['session_id']
        assert claim.result_row_id == f.entries[-1][3]
        query = ("SELECT block_kind,blocked_on_job_ids,current_session_id,orchestration_step_count,"
                 "(SELECT count(*) FROM audit_log WHERE task_id=tasks.id AND action='task_blocked_on_jobs'),"
                 "(SELECT count(*) FROM audit_log WHERE task_id=tasks.id AND action='completion_report'),"
                 "(SELECT max(id) FROM task_results WHERE task_id=tasks.id) FROM tasks WHERE id=?")

        def read() -> tuple:
            with closing(_reader(f)) as peer:
                return peer.execute(query, (key,)).fetchone()

        before = read()
        old_ids = json.dumps(_resume_payload(f, 1)['blocking_job_ids']) if f.old_wait and claim.step == 2 else None
        assert before == (None, old_ids, claim.current_session_id, claim.step, claim.step - 1,
                          claim.step, claim.result_row_id)
        parked = ('blocked_on_job', kwargs['blocked_on_job_ids'], claim.current_session_id, claim.step,
                  claim.step - int(f.old_wait), claim.step, claim.result_row_id)
        if f.old_wait:
            assert park(claim, **kwargs)
        else:
            from runtime.infrastructure.audit_logger import AuditLogger
            log = AuditLogger.log_task_blocked_on_jobs
            seen = []
            abort = RuntimeError('private park rollback')
            attempts = _attempts(f)

            def logged(logger: Any, *args: Any, **options: Any) -> None:
                log(logger, *args, **options)
                assert options['uncommitted'] and f.conn.in_transaction and f.db._lock._is_owned()
                assert tuple(f.conn.execute(query, (key,)).fetchone()) == parked and read() == before
                seen.append(key)
                if len(seen) == 1:
                    raise abort

            with patch.object(AuditLogger, 'log_task_blocked_on_jobs', logged):
                assert not park(replace(claim, current_session_id='stale'), **kwargs)
                assert not seen and read() == before and _attempts(f) == attempts
                try:
                    park(claim, **kwargs)
                except RuntimeError as exc:
                    assert exc is abort
                else:
                    raise AssertionError('park survived rollback')
                assert read() == before and _attempts(f) == attempts and not f.conn.in_transaction
                assert park(claim, **kwargs) and seen == [key, key]
        assert read() == parked
        f.parked_steps.append(claim.step)
        if f.prior == 'wait-delayed' and claim.step == 1:
            assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
            asyncio.run_coroutine_threadsafe(_take_notice(f, 'JOB-101'), loop).result(timeout=15)
        print('HISTORY park', key, claim.step, 'separate' if f.old_wait else 'stale, rollback, atomic', flush=True)
        return True

    stack.enter_context(patch.object(run_step, '_check_retry_link_required', checking))
    stack.enter_context(patch.object(f.db, 'try_park_on_jobs', parking))

    if f.prior == 'retry-proposal' and 'pair-' in f.gate:
        saved = _Dispatch.saved_failure

        def stored(proof: Any, task: dict, post: dict, start: int, end: int) -> None:
            try:
                saved(proof, task, post, start, end)
            except ValueError:
                assert task['id'] == f.target and task['current_session_id'] == f.decoded_x[0]
                assert post['session_id'] == 'foreign' and json.loads(post['decision_json']) == f.x_post['decision']
                f.foreign_result = post['id']
                raise

        stack.enter_context(patch.object(_Dispatch, 'saved_failure', stored))
    if f.prior == 'middle-wait' and 'pair-' in f.gate:
        check_wait = _Dispatch.feedback_wait

        def observed_wait(proof: Any, turn: dict, post: dict, report: Any, binding: Any,
                          audits: list, *interval: Any) -> tuple:
            try:
                return check_wait(proof, turn, post, report, binding, audits, *interval)
            except ValueError as exc:
                assert getattr(exc, 'code', None) == 'ordinary_feedback_wait' and turn['id'] == f.middle
                assert post['session_id'] == f.y_post['session_id'] and binding is None
                park, resume = audits
                assert park['id'] < resume['id'] == f.y_resume
                assert json.loads(resume['payload']) == dict(_resume_payload(f, 1), job_outcomes={'JOB-999': 'failed'})
                f.bad_outcome = resume['id']
                print('HISTORY worker outcome refused', f.middle, f.bad_outcome, flush=True)
                raise

        stack.enter_context(patch.object(_Dispatch, 'feedback_wait', observed_wait))
    if f.prior == 'retry-repeat' and 'pair-' in f.gate:
        inspect_report = _Dispatch.report
        terminal = []

        def observed_report(proof: Any, task: dict, row: dict | None, events: list, **options: Any) -> Any:
            try:
                result = inspect_report(proof, task, row, events, **options)
            except ValueError as exc:
                if task['id'] == getattr(f, 'fourth', None) and hasattr(f, 'expected_loss'):
                    assert any(b is proof.budget and receipt == f.terminal_id for b, receipt in terminal)
                    assert row['confidence_score'] == 80 and task['status'] == 'completed'
                    receipt, = [e for e in events if e['id'] == f.fourth_report]
                    assert receipt['payload']['confidence'] == 79
                    f.pair_losses.append(getattr(exc, 'code', str(exc)))
                    print('HISTORY intervening report refused', f.fourth, f.fourth_report, f.pair_losses, flush=True)
                raise
            if task['id'] == getattr(f, 'sibling', None) and result[0] is None:
                terminal.append((proof.budget, result[1]))
            return result

        stack.enter_context(patch.object(_Dispatch, 'report', observed_report))

    def historical(proof: Any, member: tuple, selection: tuple, report: Any, joined: int) -> tuple:
        if member[0] != getattr(f, 'sibling', None) or getattr(f, 'damaged', None):
            return display(proof, member, selection, report, joined)
        try:
            return display(proof, member, selection, report, joined)
        except ValueError as exc:
            if 'pair-' in f.gate:
                assert member[1] == f.db.get_task(f.sibling).current_session_id
                assert member[2] == (f.pair_rows[0][0] if f.prior in PRIOR_CANCEL else None)
                assert member[3] == f.terminal_id < joined == f.old_join
                f.pair_losses.append(getattr(exc, 'code', str(exc)))
            print('HISTORY display refused after terminal', f.mode, member[0], 'scoped', member[2],
                  'terminal', member[3], 'join', joined, getattr(exc, 'code', str(exc)), flush=True)
            raise

    def image(conn: sqlite3.Connection, key: str) -> tuple:
        return tuple(conn.execute("SELECT status,block_kind,current_session_id,orchestration_step_count,"
            "revision_count,(SELECT max(id) FROM task_results WHERE task_id=tasks.id),"
            "(SELECT count(*) FROM audit_log WHERE task_id=tasks.id AND action='orchestration_step') "
            "FROM tasks WHERE id=?", (key,)).fetchone())

    def writing(claim: Any, reason: str, *args: Any) -> Any:
        assert f.db._lock._is_owned() and f.conn.in_transaction and claim.task_id == f.sibling
        assert (claim.current_session_id, claim.result_row_id) == f.entries[-1][2:]
        pending = write(claim, reason, *args)
        steps = 2 * (claim.step - len(f.wait_posts))
        with closing(_reader(f)) as peer:
            assert image(peer, f.sibling) == ('in_progress', None, claim.current_session_id, claim.step,
                                              0, claim.result_row_id, steps - 1)
        assert image(f.conn, f.sibling) == ('pending', None, claim.current_session_id, claim.step,
                                           0, pending.result_id, steps)
        return pending

    def admitting(pending: Any, enqueue: Any) -> Any:
        claim = pending.claim
        before = f.conn.total_changes, len(f.puts)
        assert isinstance(f.db.try_retry_feedback(claim, pending.feedback), LostClaim)
        assert isinstance(admit(replace(pending, result_id=claim.result_row_id), enqueue), LostClaim)
        assert admit(pending, None) == 'not_configured'
        assert before == (f.conn.total_changes, len(f.puts))

        def publishing() -> None:
            assert f.db._lock._is_owned() and f.conn.in_transaction
            with closing(_reader(f)) as peer:
                assert image(peer, f.sibling) == image(f.conn, f.sibling) == (
                    'pending', None, claim.current_session_id, claim.step, 0, pending.result_id, (claim.step - len(f.wait_posts)) * 2)
            enqueue()
            f.feedback_writes.append(pending.result_id)

        result = admit(pending, publishing)
        assert result == 'enqueued' and f.conn.total_changes == before[0]
        return result

    def submitted(dispatcher: Any, item: tuple) -> Any:
        work = submit(dispatcher, item)
        if hasattr(f, 'bound_posts'):
            assert work in f.queue._native_work and work in f.org._native_task_users
            f.producers.append(work)
            job = (item[2] or {}).get('triggering_job_id')
            if f.prior == 'wait-delayed' and job:
                assert job in f.arrived and job not in f.notices
                f.notices[job] = work
                dispatch = work.dispatch

                def delayed() -> None:
                    assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
                    loop.call_soon_threadsafe(f.arrived[job].set)
                    assert f.resume_notice[job].wait(30)
                    dispatch()

                work.dispatch = delayed
        return work

    def claimed(owner: Any, entry: dict, manager: Any = None) -> Any:
        result = business(owner, entry, manager)
        task = owner.task
        if task.id == getattr(f, 'sibling', None) and task.block_kind == 'blocked_on_job':
            step = task.orchestration_step_count
            assert f.db._lock._is_owned() and f.conn.in_transaction
            query = ("SELECT block_kind,current_session_id,orchestration_step_count,"
                     "(SELECT count(*) FROM audit_log WHERE task_id=tasks.id AND action='task_resumed_from_jobs'),"
                     "(SELECT count(*) FROM authority_policy_v2_session_bindings WHERE root_task_id=tasks.id "
                     "AND manager_session_id=?) FROM tasks WHERE id=?")
            args = owner.session_id, task.id
            with closing(_reader(f)) as peer:
                assert peer.execute(query, args).fetchone() == ('blocked_on_job', task.current_session_id,
                                                              step, step - 1, 0)
            assert tuple(f.conn.execute(query, args).fetchone()) == (None, owner.session_id, step + 1, step, 1)
        if task.id == f.parent and task.orchestration_step_count in (3, 4, 5):
            assert f.db._lock._is_owned() and f.conn.in_transaction
            turn = task.orchestration_step_count + 1
            statement = ("SELECT block_kind,current_session_id,orchestration_step_count,active_fanout,"
                         "(SELECT count(*) FROM authority_policy_v2_session_bindings WHERE root_task_id=? "
                         "AND manager_session_id=?),(SELECT count(*) FROM audit_log WHERE task_id=? AND "
                         "action='session_start' AND json_extract(payload,'$.session_id')=?),"
                         "(SELECT count(*) FROM audit_log WHERE task_id=? AND action='fanout_join') "
                         "FROM tasks WHERE id=?")
            args = (f.parent, owner.session_id) * 2 + (f.parent, f.parent)
            with closing(_reader(f)) as peer:
                assert peer.execute(statement, args).fetchone() == (
                    'delegated', task.current_session_id, turn - 1, task.active_fanout, 0, 0, int(turn >= 5))
            assert tuple(f.conn.execute(statement, args).fetchone()) == (None, owner.session_id, turn, None, 1, 1, 1)
            f.atomic_turns.append((turn, owner.session_id))
        return result

    stack.enter_context(patch.object(f.db, '_retry_feedback_uncommitted', writing))
    stack.enter_context(patch.object(f.db, 'admit_retry_feedback', admitting))
    stack.enter_context(patch.object(_Dispatch, 'join_display', historical))
    stack.enter_context(patch.object(f.queue, '_submit', submitted))
    stack.enter_context(patch.object(TaskInvocation, '_business_uncommitted', claimed))


def _feedback_worker(f: Any, sid: str) -> Any:
    work, = [w for w in f.producers if w.invocation and w.invocation.session_id == sid]
    assert work.run.done() and work.tick_returned and work.task.done() and not work.failures
    assert not work.run.cancelled() and not work.task.cancelled()
    assert work.preparation.done() and work.preparation.result() is work.owner is None
    assert work.retirement is None  # Only visit work has a separate worker_finished owner.
    assert work not in f.queue._native_work and work not in f.org._native_task_users
    assert (work.invocation.identity, sid) not in work.invocation.store._promises
    return work


def _feedback_released(f: Any, sid: str) -> None:
    _settled(f, sid)
    work = _feedback_worker(f, sid)
    assert work.released[0] == work.invocation.identity and work.released[4] == sid


def _wait_rows(f: Any, peer: sqlite3.Connection, accepted: list, rows: list,
               events: list, turns: list) -> None:
    from runtime.models import CompletionReport
    key = f.sibling
    assert len(f.wait_posts) == PRIOR_WAITS[f.prior]
    for i, body in enumerate(f.wait_posts):
        pid, sid = accepted[i]
        step = i + 1
        start, end, report, park, resume, following = events[5*i:5*i+6]
        assert [e[1:3] for e in (start, end, report, park, resume, following)] == [
            (MANAGER, 'session_start'), (MANAGER, 'session_end'), (MANAGER, 'completion_report'),
            (MANAGER, 'task_blocked_on_jobs'), ('orchestrator', 'task_resumed_from_jobs'), (MANAGER, 'session_start')]
        assert turns[i] == start[3]['session_id'] == body['session_id'] == sid
        assert 'session_id' not in end[3] and following[3]['session_id'] == turns[i + 1]
        assert start[3]['invocation_purpose'] == 'manager_decision'
        payload = _resume_payload(f, step)
        ids = payload['blocking_job_ids']
        assert body['waiting_on_job_ids'] == [ids[2], ids[0], ids[1], ids[0]]
        assert rows[i][:6] == (pid, MANAGER, sid, 'blocked', 63, 'Job wait')
        assert json.loads(rows[i][7]) == {'_manager_self_evaluation': body['manager_self_evaluation']}
        assert rows[i][8] is None and json.loads(rows[i][14]) == ids
        attempt = f.db.get_authority_policy_v2_attempt_for_result(pid)
        assert attempt and (attempt.root_task_id, attempt.manager_agent, attempt.manager_session_id) == (key, MANAGER, sid)
        assert attempt.stage == 'admitted' and attempt.result_id == pid
        assert peer.execute('SELECT binding_id FROM authority_policy_v2_session_bindings WHERE root_task_id=? '
                            'AND manager_agent=? AND manager_session_id=?', (key, MANAGER, sid)).fetchall() == [
                                (attempt.binding_id,)]
        stage, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='authority_policy_v2_result_stage' "
                              "AND json_extract(payload,'$.attempt_id')=? AND json_extract(payload,'$.result_id')=? "
                              "AND json_extract(payload,'$.binding_id')=? AND json_extract(payload,'$.stage')='admitted'",
                              (key, attempt.attempt_id, pid, attempt.binding_id)).fetchall()
        assert start[0] < stage[0] < report[0]
        fields = {k: v for k, v in body.items() if k != 'session_id'}
        fields['waiting_on_job_ids'] = ids
        expected = CompletionReport(task_id=key, **fields)
        assert report[3] == dict(expected.model_dump(), _result_row_id=pid, _result_session_id=sid)
        assert park[3] == dict(agent=MANAGER, blocking_job_ids=ids, output_summary_excerpt='Job wait')
        assert resume[3] == payload
        for job, status in payload['job_outcomes'].items():
            assert peer.execute('SELECT task_id,agent_name,status FROM jobs WHERE id=?', (job,)).fetchall() == [
                (key, MANAGER, status)]
        print('HISTORY wait', step, pid, park[0], resume[0], following[0], payload, flush=True)
    assert peer.execute('SELECT block_kind IS NULL,blocked_on_job_ids IS NULL,blocked_on_job_ids '
                        'FROM tasks WHERE id=?', (key,)).fetchone() == (
                            1, int(not f.old_wait), json.dumps(ids) if f.old_wait else None)
    f.wait_events = events[:len(f.wait_posts) * 5]
    f.wait_rows = rows[:len(f.wait_posts)]


def _prior_feedback_rows(f: Any, peer: sqlite3.Connection) -> None:
    """Compare the exact writer pairs to frozen HTTP inputs, independently of join rendering."""
    from runtime.models import CompletionReport, NextStep

    key = f.sibling
    count = {'marked-feedback': 3, 'two-clears': 2, 'middle-child': 3, 'middle-wait': 3}.get(f.prior, 1)
    waits = PRIOR_WAITS.get(f.prior, 0)
    cancelled = f.prior in PRIOR_CANCEL
    accepted = [(row, sid) for _, task, sid, row in f.entries if task == key]
    assert len(f.bound_posts) == count and len(f.wait_posts) == waits
    assert len(accepted) == len({sid for _, sid in accepted}) == count + waits
    rows = peer.execute('SELECT id,agent,session_id,status,confidence_score,output_summary,risks_flagged,'
                        'decision_json,verdict,learnings,duration_seconds,token_count,estimated_cost,output_dir,'
                        'waiting_on_job_ids,local_ci,created_at FROM task_results WHERE task_id=? ORDER BY id',
                        (key,)).fetchall()
    interposed = f.prior in PRIOR_MIDDLE
    assert len(rows) == count * 2 + waits - int(interposed)
    # The supported schema rejects NULL before selection. The actual
    # system writer uses the distinct, literal empty string.
    assert peer.execute("SELECT \"notnull\" FROM pragma_table_info('task_results') WHERE name='session_id'").fetchone() == (1,)
    if f.prior in PRIOR_ALIASES:
        # Original fanout put, then generation-aware correction after rollback.
        assert not f.feedback_writes and sum(c.args[1] == key for c in f.publish.call_args_list) == 2
    else:
        assert f.feedback_writes == ([] if f.prior in PRIOR_CLEARS else [r[0] for r in rows[waits + 1::2]])
    consumed = f.closed_waits if f.phase == 'resume-b' else []
    assert consumed + [c.kwargs['result_row_id'] for c in f.consume.call_args_list if c.args[1] == key] == [
        p for p, _ in accepted]
    events = [(i, a, k, json.loads(p), stamp) for i, a, k, p, stamp in peer.execute(
        "SELECT id,agent,action,payload,timestamp FROM audit_log WHERE task_id=? AND action IN "
        "('session_start','session_end','completion_report','orchestration_step','task_cancelled',"
        "'task_blocked_on_jobs','task_resumed_from_jobs') ORDER BY id", (key,))]
    assert len(events) == (count + waits) * 5 + (1 if cancelled else 2) - int(interposed)
    assert f.spawn_id < events[0][0] <= events[waits * 5][0] < f.hole < events[waits * 5 + 3][0]
    assert not peer.execute('SELECT id FROM audit_log WHERE id=?', (f.hole,)).fetchone()
    turns = [sid for task, agent, sid in f.inputs if task == key and agent == MANAGER]
    assert len(set(turns)) == len(turns) == count + waits + int(not cancelled)
    assert f.takes.count(key) == f.puts.count(key) == count + waits + 1 + int(f.prior == 'wait-delayed')
    if waits:
        _wait_rows(f, peer, accepted, rows, events, turns)
        rows, events, accepted = rows[waits:], events[waits * 5:], accepted[waits:]
    assert peer.execute('SELECT manager_session_id FROM authority_policy_v2_session_bindings '
                        'WHERE root_task_id=? AND manager_agent=? ORDER BY manager_session_id',
                        (key, MANAGER)).fetchall() == [(s,) for s in sorted(turns)]
    for sid in turns:
        if f.phase == 'resume-b' and sid in turns[:2]:
            assert sid in f.closed_sessions and sid not in f.handles
        else:
            _feedback_released(f, sid)
    children = [f.triggers[0], f.middle, f.triggers[1]] if interposed else f.triggers
    for child in (*f.pipeline_legs, *children):
        sessions = [s for task, _, s in f.inputs if task == child]
        if f.prior == 'middle-wait' and child == f.middle:
            assert sessions[0] == f.y_post['session_id'] and len(set(sessions)) == 2
            _feedback_released(f, sessions.pop(0))
        child_sid, = sessions
        if f.phase == 'resume-b':
            assert child_sid in f.closed_sessions and child_sid not in f.handles
        else:
            _feedback_released(f, child_sid)
    assert len([e for e in f.db.get_audit_logs(f.carrier) if e['action'] == 'chain_auto_advance']) == 1
    row_index = event_index = cleared = 0
    for n, body in enumerate(f.bound_posts):
        step = n + 1 + waits
        posted = rows[row_index]
        row_index += 1
        start, end, report, applied = events[event_index:event_index + 4]
        event_index += 4
        assert [e[1:3] for e in (start, end, report, applied)] == [
            (MANAGER, 'session_start'), (MANAGER, 'session_end'), (MANAGER, 'completion_report'),
            ('orchestrator', 'orchestration_step')]
        pid, sid = accepted[n]
        assert turns[n + waits] == start[3]['session_id'] == body['session_id'] == sid
        assert start[3]['invocation_purpose'] == 'manager_decision' and 'session_id' not in end[3]
        assert posted[:6] == (pid, MANAGER, sid, 'completed', 63, 'Private return') and posted[8] is None
        raw = json.loads(posted[7])
        assert raw.pop('_manager_self_evaluation') == body['manager_self_evaluation']
        action = NextStep(**body['decision'])
        assert NextStep(**raw) == action
        expected = CompletionReport(task_id=key, **{k: v for k, v in body.items() if k != 'session_id'})
        assert report[3] == dict(expected.model_dump(), _result_row_id=pid, _result_session_id=sid)
        assert applied[3] == dict(step_number=step, decision=action.model_dump(exclude_none=True))
        if interposed and step == 2:
            assert action.agent == WORKER and not action.then and action.expect_verdict is None
            assert action.prompt == 'Middle work' and f.clear_ids[0] < start[0]
            (child_id, child_sid), = [(r, s) for a, k, s, r in f.entries if k == f.middle and a == 'middle']
            assert pid < child_id < rows[row_index][0]
            waiting = f.prior == 'middle-wait'
            trail = [(i, actor, kind, json.loads(payload)) for i, actor, kind, payload in peer.execute(
                "SELECT id,agent,action,payload FROM audit_log WHERE task_id=? AND action IN "
                "('session_start','session_end','completion_report','task_blocked_on_jobs',"
                "'task_resumed_from_jobs','orchestration_step') ORDER BY id", (f.middle,))]
            expected_rows = []
            assert applied[0] < trail[0][0] and trail[-1][0] < events[event_index][0]
            if waiting:
                (wait_id, wait_sid), = [(r, s) for a, k, s, r in f.entries if k == f.middle and a == 'middle-wait']
                assert pid < wait_id < child_id and wait_sid == f.y_post['session_id'] != child_sid
                y1, end1, blocked, park, resume = trail[:5]
                assert [e[1:3] for e in trail[:5]] == [(WORKER, k) for k in (
                    'session_start', 'session_end', 'completion_report', 'task_blocked_on_jobs')] + [
                        ('orchestrator', 'task_resumed_from_jobs')]
                assert y1[3]['session_id'] == wait_sid and y1[3]['invocation_purpose'] == 'worker_execution'
                assert 'session_id' not in end1[3]
                assert blocked[3] == CompletionReport(task_id=f.middle, **{
                    k: v for k, v in f.y_post.items() if k != 'session_id'}).model_dump()
                assert park[3] == dict(agent=WORKER, blocking_job_ids=['JOB-999'], output_summary_excerpt='Wait')
                assert resume[0] == f.y_resume and resume[3] == _resume_payload(f, 1)
                assert peer.execute('SELECT id,task_id,agent_name,status,exit_code FROM jobs').fetchall() == [
                    ('JOB-999', f.middle, WORKER, 'completed', 0)]
                expected_rows.append((wait_id, WORKER, wait_sid, 'blocked', 80, 'Wait', None, None, json.dumps(['JOB-999'])))
                print('HISTORY worker wait', f.middle, wait_id, park[0], resume[0], resume[3], flush=True)
            begin, finish, post = trail[5 if waiting else 0:]
            assert [e[1:3] for e in (begin, finish, post)] == [(WORKER, k) for k in (
                'session_start', 'session_end', 'completion_report')]
            assert begin[3]['session_id'] == child_sid and begin[3]['invocation_purpose'] == 'worker_execution'
            assert 'session_id' not in finish[3]
            assert post[3] == CompletionReport(task_id=f.middle, agent=WORKER, status='completed', confidence=80,
                                               output_summary='Private return').model_dump()
            expected_rows.append((child_id, WORKER, child_sid, 'completed', 80, 'Private return', None, None, None))
            assert peer.execute('SELECT id,agent,session_id,status,confidence_score,output_summary,verdict,decision_json,'
                                'waiting_on_job_ids FROM task_results WHERE task_id=? ORDER BY id',
                                (f.middle,)).fetchall() == expected_rows
            assert peer.execute('SELECT status,note,final_output_dir,block_kind,blocked_on_job_ids,current_session_id,'
                                'orchestration_step_count FROM tasks WHERE id=?', (f.middle,)).fetchone() == (
                                    'completed', 'Private return', None, None, None, child_sid, 1 + waiting)
            assert f.takes.count(f.middle) == f.puts.count(f.middle) == 1 + waiting
            assert [(a, s) for k, a, s in f.inputs if k == f.middle] == [(r[1], r[2]) for r in expected_rows]
            assert [c.kwargs['result_row_id'] for c in f.consume.call_args_list if c.args[1] == f.middle] == [
                r[0] for r in expected_rows]
            assert not peer.execute('SELECT 1 FROM authority_policy_v2_session_bindings WHERE root_task_id=?',
                                    (f.middle,)).fetchone()
            print('HISTORY middle completion', step, pid, f.middle, child_id, post[0], flush=True)
            continue
        system, feedback = rows[row_index], events[event_index]
        row_index += 1
        event_index += 1
        assert pid < system[0] and feedback[1:3] == ('orchestrator', 'orchestration_step')
        marker = {}
        if f.prior in PRIOR_CLEARS:
            label = f'level{step}' if f.prior in PRIOR_DOUBLE else 'label'
            reason = ("Invalid task attributes: {'then[0].attributes." + label +
                      "': ['archived_key']}; no next leg created")
            assert feedback[0] == f.clear_ids[cleared]
            if step == count:
                assert feedback[0] == f.feedback and f.reason == reason
            child = f.triggers[cleared]
            cleared += 1
            trigger, = [(r, s) for a, k, s, r in f.entries if k == child and a == 'inner']
            assert pid < trigger[0] < system[0]
            begin, finish, post = [e for e in f.db.get_audit_logs(child)
                                   if e['action'] in ('session_start', 'session_end', 'completion_report')]
            assert applied[0] < begin['id'] < finish['id'] < post['id'] < feedback[0]
            assert begin['payload']['session_id'] == trigger[1] and post['payload']['verdict'] == 'APPROVE'
            assert begin['agent'] == finish['agent'] == post['agent'] == action.agent
            if f.prior in PRIOR_DOUBLE and n == 0:
                assert begin['id'] < f.trigger_gap < post['id']
                assert not peer.execute('SELECT 1 FROM audit_log WHERE id=?', (f.trigger_gap,)).fetchone()
        elif f.prior in PRIOR_ALIASES:
            reason = "Invalid task attributes: {'attributes.prior': ['unknown_key']}"
            keys = ['prior'] if f.prior == 'aliases-old' else ['prior', 'current']
            assert list(raw['attributes']) == list(applied[3]['decision']['attributes']) == keys
            assert list(report[3]['decision']['attributes']) == keys
            created, renamed = [i for i, in peer.execute("SELECT id FROM audit_log WHERE task_id='config:task_attributes' "
                "AND action='org_config_write' AND json_extract(payload,'$.definition_id')=? ORDER BY id", (f.alias_id,))]
            assert created < applied[0] and created < renamed < feedback[0]
            assert (applied[0] < renamed) == (f.prior == 'aliases-between')
            assert f.db.get_task_attribute_definition(f.alias_id)['first_used_at'] is None
            assert peer.execute('SELECT key,definition_id FROM task_attribute_key_owners WHERE key IN '
                                "('prior','current') ORDER BY key").fetchall() == [('current', f.alias_id), ('prior', f.alias_id)]
            print('HISTORY alias order', f.mode, created, renamed, applied[0], feedback[0], keys, flush=True)
        elif f.prior == 'marked-feedback' and step in (1, 3):
            reason = ('Invalid initial decision attachments: task_attachment_not_found '
                      f'storage_key="absent-{step}". Correct the reference or upload the permitted source anew '
                      'before delegating. Correct in a genuinely new authorized session/result; never replay the '
                      'consumed result. At most two committed attachment-error feedback opportunities are shared '
                      'by this task across sessions and initial delegate/fanout decisions. Committed feedback '
                      'spends a chance even when enqueue is lost; current authority and revision limits still '
                      'govern. Keep task-only evidence in output_dir/recall, not Shared Artifacts.')
            marker['attachment_correction'] = dict(version=1, opportunity=1 if step == 1 else 2,
                accepted_result_id=pid, accepted_session_id=sid, feedback_result_id=system[0],
                error_code='task_attachment_not_found')
        else:
            prefix = 'fanout child 1: ' if f.prior == 'retry-fanout' else ''
            code = _retry_rejection(f)
            if f.prior.startswith('retry-'):
                _retry_history(f, peer, applied[0], feedback[0])
            reason = (f"Invalid revisit_of_task_id: {prefix}FAILED child retry for 's3_alt': {code} "
                      "(revisit_of_task_id required and must identify a valid failed predecessor). When "
                      "re-delegating to an agent with a FAILED child under this parent, you MUST set "
                      "revisit_of_task_id to that failed predecessor's task id.")
        assert system[1:-1] == (MANAGER, '', 'completed', 0, reason, '[]', *([None] * 9)), system[1:-1]
        assert type(system[4]) is int
        for stamp in (posted[-1], system[-1], feedback[4]):
            dt = datetime.fromisoformat(stamp)
            assert dt.tzinfo == timezone.utc and dt.isoformat() == stamp
        payload = dict(step_number=step, decision=dict(action='feedback', reason=reason), **marker)
        assert json.dumps(feedback[3], sort_keys=True) == json.dumps(payload, sort_keys=True)
        print('HISTORY pair', f.mode, step, pid, system[0], feedback[0],
              marker.get('attachment_correction', {}).get('opportunity'), flush=True)
    state, block, active, owner, number, revision, done, stop, note = peer.execute(
        'SELECT status,block_kind,active_chain,current_session_id,orchestration_step_count,revision_count,'
        'completed_at,cancelled_at,note FROM tasks WHERE id=?', (key,)).fetchone()
    assert done and block is active is None and (owner, number, revision) == (turns[-1], len(turns), 0)
    if cancelled:
        assert state == 'cancelled' and done == stop and note == 'cancelled by founder: Private terminal case'
        assert events[-1][1:4] == ('founder', 'task_cancelled', dict(rationale='Private terminal case', cascade=False))
    else:
        assert state == 'failed' and stop is None and note == 'agent session failed (rc=7)'
        assert events[-2][1:3] == (MANAGER, 'session_start') and events[-2][3]['session_id'] == owner
        assert events[-2][3]['invocation_purpose'] == 'manager_decision'
        assert events[-1][1:3] == (MANAGER, 'session_end') and 'session_id' not in events[-1][3]
    assert not peer.execute('SELECT 1 FROM task_completion_recoveries WHERE task_id=?', (key,)).fetchone()
    assert not peer.execute('SELECT 1 FROM manager_supersessions').fetchone()
    assert not peer.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action='task_native_launch_boundary' "
                            "AND json_extract(payload,'$.kind')='refused'", (key,)).fetchone()
    assert sorted(peer.execute('SELECT id FROM tasks WHERE parent_task_id=?', (key,)).fetchall()) == sorted(
        (child,) for child in children)
    assert row_index == len(rows) and event_index == len(events) - (1 if cancelled else 2)
    assert len(set(children)) == len(children)
    assert cleared == len(set(f.triggers)) == {'late-feedback': 1, 'two-clears': 2, 'middle-child': 2, 'middle-wait': 2}.get(f.prior, 0)
    assert not peer.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action='chain_auto_advance'", (key,)).fetchone()
    f.pair_events, f.pair_rows = events, rows
    f.terminal_id = events[-1][0]
    print('HISTORY terminal', f.mode, state, number, 'POSTs', count + waits, 'latest', rows[-1][0], flush=True)


async def _feedback_terminal(f: Any, first_done: bool, shell: dict | None) -> None:
    key = f.sibling
    count = {'marked-feedback': 3, 'two-clears': 2, 'middle-child': 3, 'middle-wait': 3}.get(f.prior, 1)
    waits = PRIOR_WAITS.get(f.prior, 0)
    for step in range(3 if f.phase == 'resume-b' else 1, waits + count + 1):
        expected = 'inner-wait' if step <= waits else 'inner-delegate'
        if f.prior == 'wait-delayed' and step in (2, 3):
            # M1 retired before the immediate A take. M2 retires before
            # B's own notice. A remains registered throughout both waits.
            if step == 2:
                f.permits.release()
            else:
                await _take_notice(f, 'JOB-201')
                assert f.notices['JOB-101'] in f.queue._native_work
                f.resume_notice['JOB-101'].set()
            assert await asyncio.wait_for(f.retired.get(), 25) == key
            if f.errors:
                raise f.errors[0]
            if step == 3:
                assert f.inert.is_set() and f.notices['JOB-101'].task.done()
                _idle(f)
        elif step != 1 or not first_done:
            await _advance(f, expected)
        action, task, sid, _ = [entry for entry in f.entries if entry[1] == key][-1]
        assert (action, task) == (expected, key)
        _settled(f, sid)
        _fanout_parked(f)
        assert not f.queue.untagged_pending('scratch', f.parent)
        if step <= waits:
            _feedback_parked(f, step, sid)
            if step == 2 and f.phase in ('park-b', 'job-loss'):
                return
            continue
        if f.prior in PRIOR_MIDDLE and step == 2:
            parent = f.db.get_task(key)
            assert parent.current_session_id == sid and parent.orchestration_step_count == step
            assert parent.block_kind == 'delegated' and parent.active_chain is None
            assert parent.note == f'Delegated to {WORKER} (child={f.middle})' and parent.revision_count == 0
            with closing(_reader(f)) as peer:
                assert peer.execute('SELECT actor_id,actor_kind FROM task_attribute_admissions WHERE task_id=?',
                                    (f.middle,)).fetchall() == [(MANAGER, 'agent')]
                assert not peer.execute('SELECT 1 FROM task_attribute_initial_values WHERE task_id=?', (f.middle,)).fetchone()
            assert list(f.queue._queue._queue) == [('scratch', f.middle, None)]
            if f.prior == 'middle-wait':
                before = len(f.puts)
                await _advance(f, 'middle-wait')
                _feedback_released(f, f.y_post['session_id'])
                parked = f.db.get_task(f.middle)
                assert parked.note == 'Wait' and parked.current_session_id == f.y_post['session_id']
                assert parked.block_kind == 'blocked_on_job' and f.parked_steps == [1]
                assert f.db.ordinary_wait_outcomes(parked) == {'JOB-999': 'completed'}
                assert f.puts[before:] == [f.middle] and not f.queue.untagged_pending('scratch', key)
                assert list(f.queue._queue._queue) == [('scratch', f.middle,
                    dict(trigger='block_submit', triggering_job_id=None))]
            before = len(f.puts)
            await _advance(f, 'middle')
            assert f.db.get_task(f.middle).status == 'completed' and f.puts[before:] == [key]
            assert sum(c.args[1] == f.middle for c in f.child_wake.call_args_list) == 1
            _feedback_released(f, f.entries[-1][2])
            _fanout_parked(f)
        elif f.prior in PRIOR_CLEARS:
            await _terminal_chain(f, key, f.inner)
            _settled(f, f.entries[-1][2])
            _fanout_parked(f)
        else:
            t = f.db.get_task(key)
            assert (t.status, t.block_kind, t.current_session_id, t.orchestration_step_count,
                    t.revision_count) == ('pending', None, sid, step, 0)
            assert not f.db.get_children(key)
        assert list(f.queue._queue._queue) == [('scratch', key, None)]
    if f.prior in PRIOR_CANCEL:
        await _cancel_pending(f, key, queued=True)
    elif f.prior in PRIOR_OVERLAP:
        assert shell is not None
        await _closing_join(shell, f, key)
    else:
        await _without_callback(f, key)


def _prior_fanout_input(f: Any, prompt: str, sid: str) -> None:
    """Compare both actual provider inputs with the peer's facts, never the renderer."""
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        saved, = peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? AND action='fanout_join'",
                              (f.parent,))
        children = peer.execute('SELECT id,created_at FROM tasks WHERE parent_task_id=? ORDER BY created_at',
                                (f.parent,)).fetchall()
        assert len({stamp for _, stamp in children}) == len(children)
        for key in (*getattr(f, 'pipeline_legs', ()), *getattr(f, 'triggers', ()),
                    getattr(f, 'middle', None), getattr(f, 'inner', None)):
            if key:
                assert f'delegate [{key}]' not in prompt
        assert f.pages[sid] == dict(notifications=[], cursor=None) and not _unread(f)
        if f.prior in PRIOR_FEEDBACK:
            assert len(f.atomic_turns) == f.step - 2 and f.atomic_turns[-1] == (f.step + 1, sid)
            assert 'Invalid revisit_of_task_id:' not in prompt and 'task_attachment_not_found' not in prompt
            assert 'BLOCKED-JOBS-RESULTS (system)' not in prompt
            if f.prior in PRIOR_CLEARS:
                assert f.reason not in prompt
            if f.step >= 4:
                assert all(row[5] not in prompt for row in f.pair_rows if row[2] == '')
        _prior_steps(f, prompt)
        if f.step >= 4:
            assert saved == f.saved_join and 'FAN-OUT JOIN CONTEXT' not in prompt
            assert '[orchestrator] chain summary' not in prompt and 'Chain aborted at' not in prompt
            return
        assert f.step == 3 and saved[1] == 'orchestrator'
        f.old_join, f.saved_join = saved[0], saved
        start, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='session_start' "
                              "AND json_extract(payload,'$.session_id')=?", (f.parent, sid)).fetchone()
        assert f.spawn_id < saved[0] < start
        width = len(f.members)
        lines = ['=== FAN-OUT JOIN CONTEXT (system) ===',
                 f'All {width} fan-out children of {f.parent} are terminal.', '']
        display = []
        for i, key in enumerate(f.members, 1):
            agent, status, note, output = peer.execute(
                'SELECT assigned_agent,status,note,final_output_dir FROM tasks WHERE id=?', (key,)).fetchone()
            result = peer.execute('SELECT id,session_id,verdict,confidence_score FROM task_results '
                                  'WHERE task_id=? ORDER BY id DESC LIMIT 1', (key,)).fetchone()
            posts = [(row, session) for _, task, session, row in f.entries if task == key]
            feedback = f.prior in PRIOR_FEEDBACK and key == f.sibling
            if feedback:
                _prior_feedback_rows(f, peer)
                assert all(row[5] not in prompt for row in f.pair_rows if row[2] == '')
                assert result == (f.pair_rows[-1][0], '', None, 0)
                assert f.terminal_id < saved[0]
            else:
                assert posts == ([result[:2]] if result else [])
            verdict, confidence = result[2:] if result else (None, 80)
            if key == getattr(f, 'peer_worker', None):
                assert (status, verdict, confidence) == ('completed', 'APPROVE', 0)
            elif feedback:
                assert status == ('cancelled' if f.prior in PRIOR_CANCEL else 'failed')
                assert not output
            elif key == getattr(f, 'sibling', None):
                assert (status, verdict, confidence) == ('failed', None, 80 if f.prior == 'absent' else 63)
                assert (result is None) == (f.prior == 'absent')
            else:
                assert result is None
            display.append(confidence)
            lines.extend([f'  [{i}/{width}] {key} ({agent})', f'       Status: {status}'])
            if verdict:
                lines.append(f'       Verdict: {verdict}')
            lines.append(f'       Confidence: {confidence}')
            if note:
                lines.append(f'       Summary: {note[:200]}')
            if output:
                lines.append(f'       Output dir: {output}')
            if status == 'failed':
                lines.append(f'       Failure: {note}')
            lines.append('')
        lines.extend([
            "Manager's join directive: Compare both reports", '',
            'Inspect any child via `happyranch details <id>` or `happyranch audit <id>`. Decide the next step '
            '(delegate, done, escalate, or fanout again) based on these outcomes.', '',
            'IMPORTANT: When re-delegating (retrying) any FAILED child above, you MUST set `revisit_of_task_id` '
            "on your delegate decision to the FAILED child's task id. Example: "
            '{"action": "delegate", "agent": "...", "prompt": "...", "revisit_of_task_id": "<FAILED child id>"}. '
            'Omitting this field when re-delegating to a failed-slice agent is a HARD REJECT — the orchestrator '
            'will deny the delegate and ask you to retry with the field set.',
            '=========================================',
        ])
        if f.prior in PRIOR_FEEDBACK:
            assert display == [80, 0]
        assert json.loads(saved[2]) == dict(width=width, children_ids=f.members, context_markdown='\n'.join(lines))
        assert prompt.count('\n'.join('    ' + line for line in lines)) == 1
        assert prompt.count('FAN-OUT JOIN CONTEXT') == 1
        print('HISTORY literal join', f.mode, saved[0], display, flush=True)


async def _prior_workers(f: Any) -> None:
    before_peer = f.prior in ('cancel-first', 'mixed')
    f.older, f.peer_worker = f.members[:2] if before_peer else reversed(f.members)
    assert list(f.queue._queue._queue) == [('scratch', key, None) for key in f.members]
    if before_peer:
        await _cancel_pending(f, f.older, queued=True, remaining=tuple(f.members[1:]))
    _fanout_parked(f)
    assert not f.queue.untagged_pending('scratch', f.parent)
    f.permits.release()
    assert await asyncio.wait_for(f.retired.get(), 30) == f.peer_worker
    if f.errors:
        raise f.errors[0]
    assert f.entries[-1][:2] == ('peer', f.peer_worker)
    _settled(f, f.entries[-1][2])
    if f.prior != 'cancel-first':
        _fanout_parked(f)
        assert not f.queue.untagged_pending('scratch', f.parent)
        if f.prior in ('prefix', 'failed', 'mixed'):
            f.debtor = f.members[-1]
            await _refuse_pending(f, f.debtor, 1 if f.prior == 'prefix' else 3)
            f.old_debits, f.old_work = f.child_debits, f.retired_child
            assert f.spawn_id < f.old_debits[0]
        if f.prior in ('prefix', 'cancel-last'):
            await _cancel_pending(f, f.older, queued=f.prior == 'cancel-last')
    with closing(_reader(f)) as peer:
        for key in set(f.members) - {f.peer_worker}:
            assert not peer.execute('SELECT 1 FROM task_results WHERE task_id=?', (key,)).fetchone()
            assert not peer.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action IN "
                                    "('session_start','session_end','completion_report')", (key,)).fetchone()
        if f.prior != 'failed':
            control, = peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? AND action='task_cancelled'",
                                    (f.older,))
            assert control[0] > f.spawn_id and control[1] == 'founder'
            assert json.loads(control[2]) == dict(rationale='Private terminal case', cascade=False)
            if f.prior == 'prefix':
                assert control[0] > f.old_debits[-1]
            else:
                assert not peer.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action='task_native_launch_boundary'",
                                        (f.older,)).fetchone()
        else:
            denied = run_step._check_retry_link_required(f.org.orchestrator, f.parent,
                                                        target_agent=WORKER, revisit_of_task_id=None)
            assert denied and 'retry_link_required' in denied


async def _prior_display(shell: dict, f: Any) -> None:
    assert sum(not t.done() for t in f.queue._worker_tasks) >= 2
    f.carrier, f.sibling = f.members
    first, = f.db.get_children(f.carrier)
    f.pipeline_legs = [first]
    assert list(f.queue._queue._queue) == [('scratch', first, None), ('scratch', f.sibling, None)]
    # Delay one taken item before submission. Only the other branch and
    # its descendants can reach a provider until that branch is terminal.
    manager_first = f.prior in ('manager-first', 'feedback-first', 'cancel-feedback-first')
    f.bound_posts, f.wait_posts, f.triggers, f.clear_ids = [], [], [], []
    if f.variant == 'plain-prior-stop' or f.prior in PRIOR_REPEAT:
        f.older = f.carrier
    delayed = first if manager_first else f.sibling
    f.children.append(delayed)
    f.held_peer, f.peer_taken = asyncio.Event(), asyncio.Event()
    try:
        f.permits.release()
        if not manager_first:
            assert await asyncio.wait_for(f.retired.get(), 30) == first
            if f.errors:
                raise f.errors[0]
            f.permits.release()
        await asyncio.wait_for(f.peer_taken.wait(), 10)
        if manager_first:
            await _manager_failure(f)
        else:
            f.pipeline_legs.append(json.loads(f.db.get_task(f.carrier).active_chain)['current_child_id'])
            await _advance(f, 'pipeline-last')
            if f.prior in ('retry-earlier', *PRIOR_EXTERNAL):
                await _retry_target(f)
            elif f.prior in PRIOR_LOOKUPS:
                f.target = (f.carrier if f.prior.endswith('-carrier') else
                            'TASK-999999' if f.prior.endswith('-missing') else f.db.next_task_id())
                with closing(_reader(f)) as peer:
                    f.before_ids = [k for k, in peer.execute('SELECT id FROM tasks ORDER BY rowid')]
                    carrier, = peer.execute('SELECT carrier_task_id FROM workflow_seq_runs').fetchone()
                    visits = [k for k, in peer.execute('SELECT task_id FROM workflow_seq_visits ORDER BY rowid')]
                    assert len(visits) == 4
                    assert f.before_ids == [f.parent, carrier, *visits, *f.members, *f.pipeline_legs]
                    assert (f.target in f.before_ids) == (f.prior.endswith('-carrier'))
        _fanout_parked(f)
        assert f.db.get_task(delayed).status == 'pending' and not f.queue._queue.qsize()
    finally:
        f.held_peer.set()
    try:
        assert await asyncio.wait_for(f.retired.get(), 35) == delayed
    finally:
        if f.prior in PRIOR_EXTERNAL:
            f.target_release.set()
    if f.prior in PRIOR_EXTERNAL:
        assert await asyncio.wait_for(f.retired.get(), 35) == f.target
        _idle(f)
    if f.errors:
        raise f.errors[0]
    f.children.clear()
    del f.held_peer
    if manager_first:
        f.pipeline_legs.append(json.loads(f.db.get_task(f.carrier).active_chain)['current_child_id'])
        await _advance(f, 'pipeline-last')
    else:
        await _manager_failure(f, first_done=True, shell=shell)
    carrier = f.db.get_task(f.carrier)
    assert carrier.status == 'completed' and carrier.note == 'carrier chain complete'
    assert not carrier.current_session_id and not carrier.active_chain and f.carrier not in f.takes
    assert not f.db.get_latest_completion_report(f.carrier)
    for key in f.pipeline_legs:
        assert f.db.get_latest_completion_report(key).verdict == 'APPROVE' and f.takes.count(key) == 1


def _original_tag(f: Any, child: str) -> Any:
    item = _queued_return(f)
    parent = f.db.get_task(f.parent)
    assert item.attachment is f.org.orchestrator._workflow_continuation and item.roster and not item.repair
    action, task, sid, result = [entry for entry in f.entries if entry[1] == f.parent][-1]
    assert (action, task, sid) == ('delegate', f.parent, f.previous)
    assert item.identity[3:9] == (f.parent, MANAGER, 'engineering', f.step, sid, result)
    assert item.identity[10] == parent.revision_count and item.identity[11][0] == child
    with closing(_reader(f)) as peer:
        assert peer.execute('SELECT generation FROM task_pause_controls WHERE root_task_id=?',
                            (f.parent,)).fetchone() == (item.identity[12],)
        assert peer.execute('SELECT session_id,id,status,confidence_score,output_summary,verdict FROM task_results '
                            'WHERE task_id=?', (child,)).fetchall() == [
            (*item.identity[11][1:3], 'completed', 80, 'Private return', None)]
    f.expected_tag = item
    return item


async def _repeat_delegation(f: Any) -> None:
    # Even on the sole-stop arm the first worker returns on its original tag.
    f.step = 4
    f.previous = f.entries[-1][2]
    f.fourth, = f.children
    f.actions.insert(0, 'delegate')
    await _advance(f, 'child')
    assert f.db.get_task(f.fourth).status == 'completed' and not _unread(f)
    _feedback_released(f, f.entries[-1][2])
    tag = _original_tag(f, f.fourth)
    await _advance(f, 'delegate')
    assert f.deliveries == [tag] and f.deliveries[0] is tag
    assert f.takes.count(f.parent) == f.puts.count(f.parent) == 5 and f.actions == ['done']
    assert f.atomic_turns == [(4, f.previous), (5, f.entries[-1][2])]
    _feedback_released(f, f.entries[-1][2])
    assert f.children.pop(0) == f.fourth
    fifth, = f.children
    assert fifth != f.fourth
    parent = f.db.get_task(f.parent)
    assert parent.note == f'Delegated to {WORKER} (child={fifth})' and parent.block_kind == 'delegated'
    assert parent.active_fanout is None and parent.orchestration_step_count == 5
    if f.variant == 'sole-stop':
        assert json.loads(parent.active_chain)['current_child_id'] == fifth
    else:
        assert parent.active_chain is None
    with closing(_reader(f)) as peer:
        assert [k for k, in peer.execute('SELECT id FROM tasks ORDER BY rowid')] == [*f.before_ids, f.fourth, fifth]
        steps, results = _step_records(peer, f.parent)
        assert [r[2]['step_number'] for r in steps[-2:]] == [4, 5]
        assert [r[2]['decision']['action'] for r in steps[-2:]] == ['delegate', 'delegate']
        assert [r[2] for r in results[-2:]] == [sid for _, sid in f.atomic_turns]
        assert results[-2][0] < tag.identity[11][2] < results[-1][0] == f.entries[-1][3]
        assert sum(c.kwargs.get('result_row_id') == results[-1][0] for c in f.consume.call_args_list) == 1
        assert peer.execute("SELECT assigned_agent,brief,revisit_of_task_id FROM tasks WHERE id IN (?,?,?)",
                            (f.carrier, f.fourth, fifth)).fetchall() == [(WORKER, 'ordinary work', None)] * 3
        start, end, report = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action IN "
            "('session_start','session_end','completion_report') ORDER BY id", (f.fourth,)).fetchall()
        launch, = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND action='session_start' AND "
                               "json_extract(payload,'$.session_id')=?", (f.parent, parent.current_session_id)).fetchone()
        assert f.old_join < steps[-2][0] < start[0] < end[0] < report[0] < launch < steps[-1][0]
        f.fourth_report = report[0]
    print('HISTORY applied 4→5', f.mode, f.fourth, f.fourth_report, fifth, flush=True)


async def _prior_terminal(shell: dict, f: Any) -> None:
    """Close the preceding obligation on its own genuine step-three allocation and wake."""
    if f.phase != 'resume-b':
        f.actions.insert(0, 'delegate')
        await _advance(f, 'delegate')
    parent = f.db.get_task(f.parent)
    assert parent.orchestration_step_count == 3 and parent.block_kind == 'delegated'
    if f.prior:
        f.members = json.loads(parent.active_fanout)['children_ids']
        f.step, f.previous = 3, parent.current_session_id
        with closing(_reader(f)) as peer:
            steps, results = _step_records(peer, f.parent)
            assert steps[-1][2]['step_number'] == 3 and steps[-1][2]['decision']['action'] == 'fanout'
            assert results[-1][2] == f.previous
            assert [row for _, key, sid, row in f.entries if (key, sid) == (f.parent, f.previous)] == [results[-1][0]]
            if f.phase != 'resume-b':
                assert f.entries[-1][3] == results[-1][0]
            spawn, = peer.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? AND action='fanout_spawned'",
                                  (f.parent,))
            f.spawn_id = spawn[0]
            assert steps[-1][0] < f.spawn_id and spawn[1] == MANAGER
            assert json.loads(spawn[2]) == dict(agent=MANAGER, width=len(f.members), children_ids=f.members)
        _fanout_parked(f)
        if f.phase == 'resume-b':
            _feedback_parked(f, 2, f.wait_posts[1]['session_id'])
            await _feedback_terminal(f, False, shell)
        elif f.prior in PRIOR_DISPLAY:
            await _prior_display(shell, f)
            if f.phase in ('park-b', 'job-loss'):
                return
        else:
            await _prior_workers(f)
        if f.prior not in PRIOR_OVERLAP:
            _fanout_parked(f)
            assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
            await _advance(f, 'delegate')
        assert f.puts.count(f.parent) == f.takes.count(f.parent) == 4 and not f.deliveries and not _unread(f)
        assert f.db.get_task(f.parent).active_fanout is None and f.actions == ['done']
        _settled(f, f.entries[-1][2])
        with closing(_reader(f)) as peer:
            steps, results = _step_records(peer, f.parent)
            assert steps[-1][0] > f.old_join and steps[-1][2]['step_number'] == 4
            assert steps[-1][2]['decision']['action'] == 'delegate' and f.entries[-1][3] == results[-1][0]
            if f.prior in PRIOR_FEEDBACK:
                _feedback_released(f, f.entries[-1][2])
                assert sum(c.kwargs.get('result_row_id') == results[-1][0] for c in f.consume.call_args_list) == 1
            assert results[-1][2] == f.entries[-1][2] != f.previous
            if f.prior in PRIOR_LOOKUPS:
                current, = f.children
                assert [k for k, in peer.execute('SELECT id FROM tasks ORDER BY rowid')] == [*f.before_ids, current]
                note, block, chain = peer.execute('SELECT note,block_kind,active_chain FROM tasks WHERE id=?',
                                                  (f.parent,)).fetchone()
                assert note == f'Delegated to {WORKER} (child={current})' and block == 'delegated'
                if f.variant == 'sole-stop' and f.prior not in PRIOR_REPEAT:
                    assert json.loads(chain)['current_child_id'] == current
                else:
                    assert chain is None
                now = f.db.verify_retry_link(f.sibling, 's3_alt', f.target).reason
                assert now == ('retry_not_found' if f.prior.endswith('-missing') else 'retry_not_failed')
                print('HISTORY lookup', f.prior, f.target, _retry_rejection(f), 'allocated', current, 'now', now, flush=True)
            if f.prior in (*PRIOR_WORKERS, *PRIOR_REPEAT) or f.variant == 'plain-prior-stop':
                fields = ('task_type', 'team', 'assigned_agent', 'brief', 'session_timeout_seconds',
                          'model_override', 'reasoning_effort_override', 'override_source')
                old, current = (f.db.get_task(k) for k in (f.older, f.children[0]))
                assert all(getattr(old, name) == getattr(current, name) for name in fields)
                assert old.revisit_of_task_id is None
                assert current.revisit_of_task_id == (f.older if f.prior == 'failed' else None)
        print('HISTORY applied 3→4', f.mode, f.members, f.old_join, f.children, flush=True)
        if f.prior in PRIOR_REPEAT:
            await _repeat_delegation(f)
        return
    if f.variant in ('prior-carrier-later', 'sole-prior-carrier'):
        f.members = json.loads(parent.active_fanout)['children_ids']
        peer, f.sibling = f.members
        f.inner, = f.db.get_children(f.sibling)
        f.children.append(peer)
        f.step, f.previous = 3, parent.current_session_id
        f.permits.release()
        assert await asyncio.wait_for(f.retired.get(), 45) == peer
        if f.errors:
            raise f.errors[0]
        assert f.entries[-1][:2] == ('child', peer)
        _fanout_parked(f)
        await _advance(f, 'inner')
        f.last_inner = json.loads(f.db.get_task(f.sibling).active_chain)['current_child_id']
        _fanout_parked(f)
        await _advance(f, 'last-inner')
        assert f.db.get_latest_completion_report(f.last_inner).verdict == 'APPROVE'
        carrier = f.db.get_task(f.sibling)
        assert carrier.status == 'completed' and carrier.note == 'carrier chain complete'
        assert not carrier.current_session_id and not carrier.active_chain and f.sibling not in f.takes
        assert not f.db.get_latest_completion_report(f.sibling)
        f.older = f.sibling
        f.children.clear()
        del f.step, f.previous
    else:
        f.older, = f.children
        if f.variant in ('prior-retry', 'retry-stop'):
            await _refuse_pending(f, f.older, 3)
        else:
            chain = json.loads(parent.active_chain)
            assert chain['current_child_id'] == f.older and chain['step_index'] == 0 and chain['legs']
            refused = f.variant == 'prior-refused' or f.gate.startswith('tagged-')
            if refused:
                await _refuse_pending(f, f.older, 1)
            await _cancel_pending(f, f.older, queued=not refused)
            assert f.db.get_task(f.parent).active_chain is None
        assert not any(e['action'] in ('session_start', 'session_end', 'completion_report')
                       for e in f.db.get_audit_logs(f.older))
        f.children.clear()
    assert not _unread(f)
    await _advance(f, 'delegate')
    assert f.db.get_task(f.parent).orchestration_step_count == 4
    if f.variant in ('prior-retry', 'retry-stop'):
        prior, = f.deliveries
        assert not prior.repair and prior.identity[11][0] == f.older and prior.identity[6] == 3
    else:
        assert not f.deliveries
    with closing(_reader(f)) as reader:
        events, _ = _step_records(reader, f.parent)
        current = events[-1][0]
        assert events[-1][2]['step_number'] == 4 and events[-2][2]['step_number'] == 3
        if f.variant in ('prior-carrier-later', 'sole-prior-carrier'):
            spawn, join = reader.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? "
                "AND action IN ('fanout_spawned','fanout_join') ORDER BY id", (f.parent,)).fetchall()
            assert events[-2][0] < spawn[0] < join[0] < current
            assert spawn[1] == MANAGER and join[1] == 'orchestrator'
            assert json.loads(spawn[2]) == dict(agent=MANAGER, width=2, children_ids=f.members)
            assert json.loads(join[2])['children_ids'] == f.members
            f.old_join = join[0]
        else:
            action = 'task_native_launch_boundary' if f.variant in ('prior-retry', 'retry-stop') else 'task_cancelled'
            terminal, = reader.execute("SELECT max(id) FROM audit_log WHERE task_id=? AND action=?",
                                       (f.older, action)).fetchone()
            assert events[-2][0] < terminal < current
            assert f.db.get_task(f.older).brief == f.db.get_task(f.children[0]).brief == 'ordinary work'
    print('HISTORY proven step 3', f.mode, f.older, 'before', current, flush=True)


async def _prefix(shell: dict, f: Any) -> None:
    if not getattr(f, 'pair', None) and not hasattr(f, 'spent_join'):
        await _configure(shell, f)
    if f.scale is not None:
        f.parent = None
        history = await asyncio.to_thread(_background_settings, shell)
        await _seed_pages(shell, f, history)
    response = await f.client.post(API, headers=f.auth,
        json=dict(owner=MANAGER, team='engineering', brief='Private return'))
    assert response.status_code == 200, response.status_code
    f.parent = response.json()['task_id']
    pending = f.db.get_task(f.parent)
    assert pending.status.value == 'pending' and pending.current_session_id is None
    if f.scenario == 'nested':
        f.outer = f.parent
        await _advance(f, 'fanout')
        f.sibling, f.parent = json.loads(f.db.get_task(f.outer).active_fanout)['children_ids']
        assert shell['s6queue'](f) == [f.sibling, f.parent]
        f.permits.release()
        assert await asyncio.wait_for(f.retired.get(), 30) == f.sibling
        if f.errors:
            raise f.errors[0]
        assert f.entries[-1][:2] == ('sibling', f.sibling) and shell['s6queue'](f) == [f.parent]
        _outer_waiting(f)
    if f.scenario == 'lineage-child' or f.variant in RETRY_SELECTIONS or f.variant == 'retry-blocked':
        _lineage(shell, f)
    if f.scenario == 'capped-child':
        # Establish the worker of record before the structural carrier.
        f.actions.insert(0, 'delegate')
        await _advance(f, 'delegate')
        await _advance(f, 'child')
        assert f.db.get_task(f.children[0]).status.value == 'completed'
    if f.phase != 'ordinary':
        await _advance(f, 'start')
        for node in OUTCOMES:
            await _advance(f, node)
        run, = f.conn.execute('SELECT state FROM workflow_seq_runs WHERE source_task_id=?', (f.parent,))
        assert run[0] == 'finished'
        if f.scenario == JOIN_EVENT:
            assert f.actions.pop(0) == 'wait'
            await _advance(f, 'delegate')
            f.purpose = _event_identity(f)
            return
        if f.scenario not in UNTAGGED_REFUSALS or f.scenario.startswith('control-'):
            await _advance(f, 'wait')
            if f.loss == 'prior-unpaid':
                await _prior_wait_charge(f)
        if f.scenario in UNTAGGED_REFUSALS:
            # The last visit has fully retired. No live sibling can release capacity.
            _idle(f)
            assert not _watermark(f)["journal"]
            source = f.db.get_task(f.parent)
            f.step, f.previous = source.orchestration_step_count, source.current_session_id
            assert f.step == (1 if f.scenario.startswith('unread-') else 2)
            assert source.block_kind == 'delegated' and shell['s6queue'](f) == [f.parent]
            with closing(_reader(f)) as peer:
                notice, = peer.execute('SELECT notification_id FROM workflow_seq_inbox').fetchone()
                spent = peer.execute('SELECT notification_id FROM workflow_seq_consumed_notifications').fetchall()
                result, = peer.execute('SELECT id FROM task_results WHERE task_id=? AND session_id=?',
                                       (f.parent, f.previous)).fetchone()
                receipt, = peer.execute('SELECT id FROM workflow_seq_consumption_receipts WHERE result_id=?',
                                        (result,)).fetchone()
            assert spent == ([(notice,)] if f.step == 2 else [])
            f.purpose = _event_identity(f)
            assert f.purpose == (f.previous, f.step, result, receipt, (notice,) if not spent else (), None, None, ())
            print('PURPOSE before take', f.scenario, f.purpose, flush=True)
            return
    if f.scenario in ('spent', 'later'):
        f.actions.insert(0, 'causal')
        with ExitStack() as publication:
            if f.cut in ('publish', 'displaced', 'returned'):
                _publication_cut(publication, f)
            await _advance(f, 'causal')
        _, _, old, f.causal = f.entries[-1]
        _settled(f, old)
        with closing(_reader(f)) as reader:
            assert reader.execute('SELECT status,current_session_id,orchestration_step_count FROM tasks '
                'WHERE id=?', (f.parent,)).fetchone() == ('pending', old, 3)
            (f.generation,), = reader.execute("SELECT generation_id FROM authority_policy_v2_root_dispatch "
                "WHERE state='pending' AND expected_manager_session_id=?", (old,))
            assert reader.execute('SELECT state,next_session_id FROM authority_policy_v2_recovery_notifications '
                'WHERE notification_id=?', (f.generation,)).fetchall() == [
                    ('publishing' if f.cut in ('publish', 'displaced', 'returned') else 'published', None)]
        if f.cut == 'displaced':
            await _displaced_generation(f)
            return
        if f.cut == 'publish':
            await asyncio.to_thread(_publication_result, f)
            return
        if f.cut == 'decision':
            await _decision_cut(f)
            return
        if f.cut == 'returned':
            await _advance(f, 'delegate')
            f.receipt = (f.generation, f.causal, f.spawn[0])
            with closing(_reader(f)) as reader:
                _applied_receipt(f, reader)
            assert _writer_stages(f).count('publish_returned') == 1
            return
    if f.scenario == 'lineage-child':
        assert f.actions.pop(0) == 'delegate'
        f.actions[:0] = ['over-depth', 'remote-retry']
        before = _watermark(f)
        await _advance(f, 'over-depth')
        _feedback(f, 3, 'lineage_record_limit_20', before, [])
        await _advance(f, 'remote-retry')
    elif f.variant == 'direct-archive-history':
        # Same delegate and selection. The older verdict closes its chain.
        f.actions.insert(0, 'delegate')
        await _advance(f, 'delegate')
        assert f.db.get_task(f.parent).orchestration_step_count == 3
        await _advance(f, 'child')
        f.older = f.children.pop()
        assert f.db.get_task(f.older).status == 'completed' and f.db.get_task(f.parent).active_chain is None
        _settled(f, f.entries[-1][2])
        await _advance(f, 'delegate')
    elif f.prior or f.variant in HISTORY:
        await _prior_terminal(shell, f)
        if f.phase in ('park-b', 'job-loss'):
            return
    elif f.scenario == 'manager-tail':
        await _producer_tail(f)
    elif f.variant.startswith('ordinary-source-'):
        await _closing_pair(f)
        return
    elif f.scenario == 'recovered-last' and f.loss == 'join-capacity' and f.variant == 'inherit':
        await _retired_retry(f)
    else:
        await _advance(f, 'delegate')
    parent = f.db.get_task(f.parent)
    f.step, f.previous = parent.orchestration_step_count, parent.current_session_id
    if f.prior in PRIOR_FEEDBACK and f.gate:
        assert f.step == 4 + int(f.prior in PRIOR_REPEAT)
        key = f.triggers[0] if f.prior in PRIOR_CLEARS else f.sibling
        if f.prior in PRIOR_MIDDLE and f.gate == 'late-prepare':
            key = f.middle
        if f.prior in PRIOR_REPEAT:
            key = f.fourth
        f.retired_child = _feedback_worker(f, f.db.get_task(key).current_session_id)
    if f.scenario in ('spent', 'later'):
        assert f.spawn == (f.entries[-1][3], f.children[0])
        f.receipt = (f.generation, f.causal, f.spawn[0])
        with closing(_reader(f)) as reader:
            _applied_receipt(f, reader)
        print('SPENT acknowledged after committed spawn', f.receipt, f.spawn[1], flush=True)
    if f.variant == 'legacy-joint':
        f.members = json.loads(parent.active_fanout)['children_ids']
        f.sibling = f.members[0]
        f.children.append(f.sibling)
        f.inner, = f.db.get_children(f.sibling)
        f.joint_trigger = f.inner
        await _terminal_chain(f, f.sibling, f.inner)
        _fanout_parked(f)
        assert shell['s6queue'](f) == [f.members[1]]
        f.sibling = f.members[1]
        await _manager_failure(f)
        assert all(f.db.get_task(key).status == 'failed' for key in f.members)
        assert f.db.get_task(f.sibling).note != f.reason
        _original_ready(f)
        return
    if f.variant == 'plain-prior-stop':
        assert f.step == 4 + int(f.prior in PRIOR_REPEAT) and not parent.active_chain and not parent.active_fanout
        current, = f.children
        if f.gate == 'tagged-pair-select':
            _move_feedback(f)
        await _advance(f, 'child')
        assert f.db.get_task(current).status == 'completed' and not _unread(f)
        if f.prior == 'retry-next':
            assert f.db.verify_retry_link(f.sibling, 's3_alt', current).reason == 'retry_not_failed'
        if f.gate == 'tagged-pair-select':
            assert f.pair_losses == [f.expected_loss] and f.db.get_task(f.parent) == parent
            assert f.puts == f.takes and len(f.deliveries) == int(f.prior in PRIOR_REPEAT) and not f.queue._pending_counts
            return
        if f.gate == 'tagged-put-conflict':
            assert f.put_order == ['registered', 'callback'], 'published despite intervening old owner'
            assert not f.queue._queue.qsize() and not f.queue._pending_counts and not f.queue._pending_deliveries
            assert f.puts == f.takes and not f.deliveries and f.db.get_task(f.parent) == parent
            assert f.actions == ['done'] and not f.db.get_task(f.older).current_session_id
            return
        if not f.queue._queue.qsize():
            assert len(f.deliveries) == int(f.prior in PRIOR_REPEAT) and f.takes == f.puts
            assert f.db.get_task(f.parent) == parent and not f.queue._pending_counts
            print('PLAIN no put after terminal worker', f.mode, current, flush=True)
        assert f.queue._queue.qsize() == 1, 'missing original tagged return for current worker'
        delivery = _original_tag(f, current) if f.prior in PRIOR_FEEDBACK else _queued_return(f)
        assert not delivery.repair and delivery.identity[11][0] == current and delivery.identity[6] == f.step
        if 'pair-' in f.gate:
            assert delivery is f.published
            return
        from runtime.orchestrator.prompt_loader import load_agent_with_revision
        from runtime.orchestrator.canonical_roster import canonical_roster
        with canonical_roster(f.org.orchestrator._paths.root):
            manager = load_agent_with_revision(f.org.orchestrator._paths, MANAGER)
            with f.db._lock:
                _dispatch_checks(f, parent, manager)
        return
    if f.variant in DIRECT_TERMINALS:
        assert f.entries[-1][:3] == ('delegate', f.parent, f.previous)
        await _terminal_chain(f, f.parent, f.children[0])
        if f.prior == 'retry-next':
            assert f.db.verify_retry_link(f.sibling, 's3_alt', f.target).reason == 'retry_not_failed'
        if f.loss == 'join-readback':
            work = f.retained_failure
            before = _watermark(f), _attempts(f)
            f.permits.release()
            await _worker_returned(f)
            _no_entry(f, *before)
            assert work in f.queue._native_work and work in f.org._native_task_users
            assert not f.queue._pending_counts and f.takes == f.puts and f.actions == ['done']
            assert f.db.get_task(f.parent).block_kind == 'delegated'
            assert not any(e['action'] == 'task_native_launch_boundary' and e['payload']['kind'] == 'refused'
                           for e in f.db.get_audit_logs(f.parent))
            print('PENDING retained producer veto on original take', f.mode, flush=True)
            return
        _original_ready(f)
        return
    if f.scenario == 'recovered-final':
        # Keep the ordinary first leg out of the no-callback provider arm.
        f.sibling = f.children.pop()
        assert shell['s6queue'](f) == [f.sibling]
        await _advance(f, 'sibling')
        parent = f.db.get_task(f.parent)
        chain = json.loads(parent.active_chain)
        child = chain['current_child_id']
        assert chain['step_index'] == 1 and child != f.sibling
        assert f.db.get_task(child).assigned_agent == WORKER
        assert f.db.get_task(f.sibling).status == 'completed'
        f.children.append(child)
    if f.scenario in RECOVERED_FANOUT:
        assert not f.children
        f.members = json.loads(parent.active_fanout)['children_ids']
        worker, = [key for key in f.members if f.db.get_task(key).assigned_agent == WORKER
                   and (f.variant != 'retry-blocked' or f.db.get_task(key).revisit_of_task_id == f.remote)]
        f.sibling, = [key for key in f.members if key != worker]
        f.children.append(worker)
        if f.variant in (*PIPELINES, *CARRIER_FAILURES):
            f.inner, = f.db.get_children(f.sibling)
            assert shell['s6queue'](f) == [worker, f.inner]
        else:
            assert shell['s6queue'](f) == f.members
        if f.variant in CLOSING_PAIR:
            await _closing_pair(f)
            return
        if f.scenario == 'recovered-last':
            if f.variant in MANAGER_FAILURES:
                await _manager_before_worker(f, worker)
                f.committed = _child_snapshot(shell, f, worker, 'retired')
                _check_consumption(f, worker)
                _joined_siblings(f)
                _original_ready(f)
                return
            await _first_sibling(f, f.sibling, worker, 'sibling')
    assert len(f.children) == 1 + int(f.scenario == 'capped-child')
    child = f.children[-1]
    if f.scale is not None:
        f.clock.clear()
    if f.scenario == 'manager-tail':
        assert f.entries[-2][2] == f.previous and f.entries[-1][:2] == ('child', child)
    else:
        if f.scenario in ('recovered-last', 'recovered-final'):
            assert f.entries[-2][2] == f.previous and shell['s6queue'](f) == [child]
        else:
            queued = f.members if f.scenario == 'recovered-first' else [child]
            if f.variant in (*PIPELINES, *CARRIER_FAILURES):
                queued = [child, f.inner]
            assert f.entries[-1][2] == f.previous and shell['s6queue'](f) == queued
        f.publish.reset_mock()
        f.child_wake.reset_mock()
        f.wake.reset_mock()
    if f.scenario.startswith('dense-') and not (f.phase == 'periodic' and f.scenario == 'dense-7417'):
        await asyncio.to_thread(_stage_volume, f)
    if f.scenario.startswith(('peer-dirty-', 'peer-malformed-')):
        f.covered = f.db.insert_audit_log('foreign', 'peer', 'authority_policy_v2_result_stage', {'result_id': -71})
    if f.scenario in ATTRIBUTE_CASES:
        await _first_edit(f, child, clear=False)
    if f.variant in EARLY_TAKES:
        await _closing_join(shell, f, child)
        return
    if f.variant in (*BOOT_CALLBACKS, *PAIRED_BOOT):
        await _advance(f, 'child')
        assert f.db.get_task(child).status == 'completed' and not f.consumptions and not f.launches
        assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
        assert not f.db.get_task(f.parent).active_chain
        if f.scenario == 'recovered-last':
            _fanout_parked(f)
        _settled(f, f.entries[-1][2])
        return
    if f.mode in ('pause', 'landed') or f.scenario == 'preclaim-legacy':
        await _defer(shell, f, child)
    if f.mode == 'unlaunched':
        await _without_callback(f, child)
        assert f.db.get_task(child).status.value == 'failed' and not f.db.get_latest_task_result(child, WORKER, f.origin)
    elif f.scenario in ('refused-child', RIVAL, HISTORICAL, *PAUSED_REFUSALS):
        f.failed_child = child
        await _refusals(f, child)
        failed = f.db.get_task(child)
        assert failed.current_session_id is None and failed.orchestration_step_count == 0
        assert not f.conn.execute('SELECT id FROM task_results WHERE task_id=?', (child,)).fetchall()
        assert not any(e['action'] in ('session_start', 'session_end', 'completion_report')
                       for e in f.db.get_audit_logs(child))
        if f.scenario == HISTORICAL:
            assert f.phase == 'lose' and f.step == 3 and not f.publish.called
            assert not f.deliveries and f.db.get_task(f.parent) == parent
            assert f.child_wake.called and f.wake.called and len(f.entries) == 7
            assert f.puts == f.takes and not f.queue._queue.qsize()
            return
    elif f.scenario in (*PRECLAIM, *PRECLAIM_RACES):
        await _preclaim_failure(shell, f, child)
        if f.scenario in ('preclaim-unknown', 'preclaim-held'):
            assert not shell['s6queue'](f) and not f.publish.called
            assert f.db.get_task(f.parent) == parent
            assert not f.deliveries and len(f.attempts) == 1
            if f.scenario == 'preclaim-held':
                assert f.child_wake.called and f.phase == 'periodic'
                _parked(f)
            return
    elif f.scenario in FAILED_CHILDREN:
        f.failed_child = child
        if f.scenario == 'executor-child':
            await _without_callback(f, child)
        else:
            await _advance(f, 'child')
        failed = f.db.get_task(child)
        assert failed.status.value == 'failed'
        assert failed.completed_at and not failed.cancelled_at
        result = f.db.get_latest_task_result(child, WORKER, failed.current_session_id)
        if f.scenario == 'executor-child':
            assert result is None and failed.note.startswith('agent session failed (rc=7')
            assert not any(e['action'] == 'completion_report' for e in f.db.get_audit_logs(child))
        else:
            assert result['id'] == f.entries[-1][3] and result['status'] == 'blocked'
            assert failed.note == 'self-blocked: Private child blocker'
        _settled(f, failed.current_session_id)
        print('FAILED child', f.mode, child, 'result', result and result['id'],
              'parent queue', shell['s6queue'](f), flush=True)
    else:
        if f.scenario == 'child-tail':
            await _producer_tail(f)
        elif f.scenario == 'recovered-first':
            await _first_sibling(f, child, f.sibling, 'child')
        elif f.scenario in RECOVERED_JOINS and f.phase == 'lose':
            await _busy_join(f)
        elif f.mode != 'landed' and f.scenario != 'manager-tail':
            await _advance(f, 'child')
        assert f.db.get_task(child).status.value == 'completed'
    if f.scenario in ('recovered-child', *RECOVERED_JOINS):
        if f.variant in ALLOCATIONS or f.variant in RETRY_SELECTIONS:
            _check_allocation(f, child)
        f.committed = _child_snapshot(shell, f, child, 'retired')
        _check_consumption(f, child)
        assert f.takes.count(child) == 1 and f.child_step == f.db.get_task(child).orchestration_step_count
        assert f.returns[0]._codex_origin.session_id == f.origin
        if f.phase == 'lose' and f.scenario in RECOVERED_JOINS:
            assert f.puts.count(f.parent) == f.takes.count(f.parent)
            assert not f.publish.called and not f.child_wake.called
            assert f.recovery_locks == [] and not f.queue._queue.qsize()
            assert f.db.get_task(f.parent) == parent and f.actions == ['done']
            await _drained(f)
            return
        if f.scenario in LOST_CHAIN:
            assert all(proc.poll() is not None for proc in f.processes)
            return
        if f.scenario in RECOVERED_THEN:
            await _recovered_then(shell, f, child)
        elif f.scenario in RECOVERED_FANOUT:
            if f.variant == 'cancelled':
                await _stopped_member(f)
            elif f.variant in (*INNER_MEMBERS, 'superseded'):
                await _inner_member(shell, f)
                if f.variant == 'pipeline-close':
                    assert f.committed == _child_snapshot(shell, f, child, 'retired')
                    return
            elif f.scenario == 'recovered-first':
                await _advance(f, 'sibling')
            _joined_siblings(f)
            if f.variant in TERMINAL_CASES:
                _original_ready(f)
                return
        else:
            assert f.recovery_locks == ['select', 'put']
        print('RECOVERED child', f.origin, f.entries[-1][2:], flush=True)
        if f.variant in BLOCKED_MEMBERS:
            failed = f.db.get_task(f.next_leg if f.scenario == 'recovered-then' else f.sibling)
            assert failed.status == 'failed' and failed.note == 'self-blocked: Private peer blocker'
            assert failed.revisit_of_task_id is None and f.queue.untagged_pending('scratch', f.parent)
            if f.variant == 'retry-blocked':
                assert failed.assigned_agent == WORKER and f.db.get_task(child).revisit_of_task_id == f.remote
            print('ORIGINAL failed member', f.mode, failed.id, failed.note, flush=True)
    if f.phase == 'ordinary':
        f.committed = _child_snapshot(shell, f, child, 'retired')
        print('A7 retired launches/deliveries/results/attempts/rows', f.mode,
              len(f.launches), f.takes.count(child), len(f.committed[1]), len(f.attempts),
              f.conn.execute('SELECT count(*) FROM session_token_usage').fetchone()[0], flush=True)
        if f.mode == 'ordinary' or f.scale is not None:
            assert len(f.committed[0]) == len(f.committed[1]) == 1
            assert not f.committed[2] and not f.consumptions
    if f.mode in RECOVERY_CASES:
        assert f.takes.count(child) == f.puts.count(child) == (2 if f.mode in ('pause', 'landed') else 1)
        assert f.puts.count(f.parent) == 2 and f.takes.count(f.parent) == 1
        assert f.queue._pending_counts[('scratch', f.parent)] == 1
        if f.mode in ('resume', 'pause'):
            _check_consumption(f, child)
        else:
            assert not f.consumptions and not f.committed[2]
            if f.mode == 'landed':
                landed, = f.committed[1]
                assert f.committed[1] == f.admitted[1]
                assert landed[:6] == (f.landed, 'integer', WORKER, f.origin, 'completed', 'Already landed')
            else:
                assert not f.committed[1]
        original, = f.returns
        assert original.task_executor == 'codex'
        assert len(set(f.launches)) == len(f.launches) == (2 if f.mode in ('resume', 'pause') else 1)
        if f.mode == 'unlaunched':
            assert original._codex_origin is None
        else:
            origin = original._codex_origin
            assert (origin.org, origin.task_id, origin.agent, origin.session_id, origin.requested_model_provider) == (
                'scratch', child, WORKER, f.origin, 'qa-private')
            if f.mode == 'landed':
                assert len(f.committed[0]) == 1
    claims = f.conn.execute('SELECT origin_session_id,recovery_session_id,provider_session_id,accepted_result_id,state '
        'FROM task_completion_recoveries WHERE task_id=?', (child,)).fetchall()
    if f.mode in ('resume','pause'):
        claim, = claims
        assert tuple(claim) == (f.origin, f.entries[-1][2], f.provider_id, f.entries[-1][3], 'callback_consumed')
        assert len(f.attempts) == 2
        from runtime.orchestrator.usage_read_model import read_efficiency, read_workload
        from datetime import timedelta
        end = datetime.now(timezone.utc) + timedelta(seconds=1)
        window = dict(now=end, timezone_name='UTC')
        workload = read_workload(f.db, **window)
        runs = {row['agent']: row['current']['task_runs'] for row in workload['agents']}
        print('A7 workload worker/manager', f.mode, runs.get(WORKER), runs.get(MANAGER), flush=True)
        assert runs == {WORKER: 2, MANAGER: f.step}
        assert read_efficiency(f.db, **window)['rows'] == []
        stats = read_efficiency(f.db, **window, executor='codex', model='gpt-5-target')
        assert stats['unattributed']['current']['recovery'] == 1
        rows = {r['run_type']: r['current'] for r in stats['rows']}
        worker = rows['worker_task']
        assert worker['runs'] == worker['usage_coverage']['known'] == worker['usage_coverage']['total'] == 1
        assert [worker[k]['value'] for k in ('fresh_input', 'reread', 'output')] == [36, 17, 11]
        print('A7 cohort worker/manager/recovery', f.mode, worker['runs'], rows['manager_decision']['runs'],
              stats['unattributed']['current']['recovery'], flush=True)
        assert rows['manager_decision']['runs'] == f.step
        assert sum(row['runs'] for row in rows.values()) == f.step + 1
    elif f.scenario in (*PRECLAIM, 'preclaim-callback'):
        assert not claims and len(f.attempts) == 1 and all(p.poll() is not None for p in f.processes)
    elif f.scenario in ('recovered-child', *RECOVERED_JOINS):
        assert len(claims) == 1 and len(f.attempts) == 2 and all(p.poll() is not None for p in f.processes)
    else:
        assert not claims and len(f.attempts) == int(f.phase == 'ordinary')
    shell['check_usage'](f, 'A7 ' + f.mode)
    assert any(call.args[1] == child for call in f.child_wake.call_args_list)
    if f.scenario in TERMINAL_RETURNS:
        if f.scenario == 'nested':
            _outer_waiting(f)
        print('CURRENT handoff', f.scenario, f.parent, f.previous, child, shell['s6queue'](f), flush=True)
        assert shell['s6queue'](f) == [f.parent], ('missing original', f.scenario)
        assert not _queued_return(f).repair
        if f.scenario in ATTRIBUTE_CASES:
            await _first_edit(f, child, clear=True)
    assert any(call.args[1] == f.parent for call in f.publish.call_args_list)
    assert shell['s6queue'](f) == [f.parent]
    if f.phase != 'ordinary':
        assert any(call.args[0] == f.parent for call in f.wake.call_args_list)
        _parked(f)
        extra = int(f.scenario == 'capped-child')
        remote = int(f.scenario in ('lineage-child', 'spent', 'later'))
        assert f.step == 3 + extra + remote
        missing = int(f.scenario in ('executor-child', 'refused-child', RIVAL, *PAUSED_REFUSALS, *PRECLAIM, 'preclaim-callback'))
        assert len(f.entries) == (8 + 2 * extra + remote - missing + 2 * (f.scenario == 'nested')
                                  + 2 * (f.variant == 'manager-child') + int(f.variant in PIPELINES[1:]) + int(f.variant == 'pipeline-sparse')
                                  + int(f.variant == 'superseded') - int(f.variant == 'cancelled')
                                  + int(f.scenario in ('recovered-then', 'recovered-final', *RECOVERED_FANOUT)))
        for _, _, sid, _ in f.entries:
            _settled(f, sid)
    if f.scale is not None:
        with closing(_reader(f)) as reader:
            sources = reader.execute('SELECT source_task_id FROM workflow_seq_source_wait_sets '
                                     'ORDER BY source_task_id').fetchall()
        expected = [(f'Z-settled-{i:02}',) for i in range(f.scale)]
        assert sources == ([(f.parent,)] if f.phase != 'ordinary' else []) + expected
        print('SCALE target', f.mode, f.parent, 'ahead 0', 'settled', f.background, flush=True)
    if f.phase in ('periodic', 'lose') or (f.phase == 'volume' and f.loss == 'drop'):
        baseline = _watermark(f)
        before = len(f.inputs), len(f.claims), len(f.snapshots), len(f.commits)
        if f.loss == 'drop':
            await _advance(f, 'loss', drop=True)
        elif f.loss == 'busy':
            await _busy_roster(f)
            await asyncio.to_thread(_reason_canaries, f)
        elif f.loss == 'drift':
            await _changed_roster(f)
        else:
            await _fault(f)
        f.clock.append(('loss', f.parent, time.monotonic_ns()))
        await _drained(f)
        _parked(f)
        if f.scenario in ('lineage-child', 'spent', 'later', HISTORICAL) or (
            f.phase == 'periodic' and f.scenario in TERMINAL_RETURNS):
            from runtime.orchestrator.prompt_loader import load_agent_with_revision
            manager = load_agent_with_revision(f.org.orchestrator._paths, MANAGER)
            assert manager is not None
            with f.db._lock:
                _dispatch_checks(f, parent, manager)
        assert before == (len(f.inputs), len(f.claims), len(f.snapshots), len(f.commits))
        assert not f.org.orchestrator._team_moves._reservations
        assert baseline == _watermark(f)
        print('LOSS after dequeue', f.loss, f.parent, f.step, f.previous, child, f.takes, flush=True)


async def _capture_order(f: Any) -> None:
    """Let a real snapshot seek reviewer DB at each worker's first roster wait."""
    from runtime.orchestrator import canonical_roster as roster, workflow_continuation as bridge
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows import authority
    from runtime.infrastructure.async_work import joined_thread

    clock = time.monotonic_ns
    ordered = f.scenario == 'ordered8'
    ready, enter, reviewer, proceed = [threading.Event() for _ in range(4)]
    actual = roster.canonical_roster
    resolve = authority.resolve_reviewer_configuration
    boundary = 'delegated_entry' if hasattr(bridge, 'delegated_entry') else 'ordinary_children'
    read = getattr(bridge, boundary)
    commit = TaskInvocation._commit_local
    prepare = TaskInvocation._prepare
    business = TaskInvocation._business_uncommitted
    thread = threading.local()
    captures, edges, joins, visits = [], [], [], []

    def reviewer_db(*args, **kwargs):
        if not getattr(thread, 'align', False):
            return resolve(*args, **kwargs)
        assert thread.depth and not f.db._lock._is_owned()
        reviewer.set()
        assert proceed.wait(5)
        start = clock()
        result = resolve(*args, **kwargs)
        visits.append((threading.get_ident(), start, clock()))
        return result

    def capture():
        for index in range(8):
            thread.align = index == 7 and not ordered
            if thread.align:
                ready.set()
                assert enter.wait(8)
            start = clock()
            item = f.org.workflow_authority.capture_admission()
            assert item.ready.snapshot_bytes
            captures.append((start, clock()))
        ready.set()

    @contextmanager
    def traced(root, **kwargs):
        depth = getattr(thread, 'depth', 0)
        stage = getattr(thread, 'stage', None)
        began = clock()
        owned = f.db._lock._is_owned()
        if stage and not depth and stage == f.scenario:
            proceed.set()
        acquired = None
        try:
            with actual(root, **kwargs):
                acquired = clock()
                thread.depth = depth + 1
                try:
                    yield
                finally:
                    thread.depth = depth
        finally:
            if stage:
                edges.append((stage, threading.get_ident(), depth, owned, began, acquired, clock()))

    def at(stage, function, *args, **kwargs):
        assert not f.db._lock._is_owned()
        if stage == f.scenario:
            enter.set()
            assert reviewer.wait(5)
        thread.stage = stage
        try:
            return function(*args, **kwargs)
        finally:
            thread.stage = None

    def children(orch, task, **kwargs):
        if task.id != f.parent or getattr(thread, 'stage', None) == 'writer':
            return read(orch, task, **kwargs)
        if getattr(thread, 'stage', None) == 'staging':
            assert f.db._lock._is_owned() and f.conn.in_transaction and kwargs.get('manager')
            joins.append(('staging', thread.depth))
            return read(orch, task, **kwargs)
        stage = 'prepared' if joins else 'eligibility'
        joins.append(stage)
        return at(stage, read, orch, task, **kwargs)

    def writer(owner, ctx=None):
        return at('writer', commit, owner, ctx)

    def staging(owner):
        assert owner.metadata['ordinary_return'] and owner.task.id == f.parent
        return at('staging', prepare, owner)

    def nested(owner, *args, **kwargs):
        assert f.db._lock._is_owned() and f.conn.in_transaction
        joins.append(('nested', getattr(thread, 'depth', 0)))
        return business(owner, *args, **kwargs)

    with patch.object(authority, 'resolve_reviewer_configuration', reviewer_db), \
            patch.object(roster, 'canonical_roster', traced), patch.object(bridge, boundary, children), \
            patch.object(TaskInvocation, '_commit_local', writer), patch.object(TaskInvocation, '_prepare', staging), \
            patch.object(TaskInvocation, '_business_uncommitted', nested):
        worker = asyncio.create_task(joined_thread(capture))
        try:
            assert await asyncio.to_thread(ready.wait, 8)
            f.permits.release()
            await _worker_returned(f)
        finally:
            enter.set()
            proceed.set()
            await worker
    take = [stamp for kind, key, stamp in f.clock if kind == 'take' and key == f.parent][-1]
    print('ORDER', f.scenario, 'take', take, 'captures', captures, 'reviewer', visits,
          'joins', joins, 'edges', edges, flush=True)
    assert len(captures) == 8 and sum(end < take for _, end in captures) == (8 if ordered else 7)
    first = [edge for edge in edges if not edge[2]]
    assert first and not any(edge[3] for edge in first), 'first roster wait under DB'
    assert joins == ['eligibility', ('staging', 1), 'prepared', ('nested', 1)]
    assert {edge[0] for edge in first} == {'eligibility', 'staging', 'prepared', 'writer'}
    if not ordered:
        (other, start, done), = visits
        stage, ident, _, _, begin, acquired, _ = next(edge for edge in first if edge[0] == f.scenario)
        assert other != ident and take < captures[-1][0] <= begin <= start <= done <= acquired
    assert f.entries[-1][:2] == (f.ending, f.parent)


async def _busy_join(f: Any) -> None:
    """Hold only after actual consumption. Let a peer and the loop run during contention."""
    from runtime.orchestrator.canonical_roster import canonical_roster
    from runtime.infrastructure.async_work import joined_thread

    loop = asyncio.get_running_loop()
    entered, waiting = asyncio.Event(), asyncio.Event()
    held, release = threading.Event(), threading.Event()
    handoff = run_step._handoff_recovery_parent
    spans, ticks = [], []

    def blocked(db, **kwargs):
        assert f.consumptions and not db._lock._is_owned()
        loop.call_soon_threadsafe(entered.set)
        assert held.wait(6)
        start = time.monotonic_ns()
        loop.call_soon_threadsafe(waiting.set)
        result = handoff(db, **kwargs)
        assert not result
        spans.append((start, time.monotonic_ns()))
        return result

    def hold():
        with canonical_roster(f.root):
            held.set()
            assert release.wait(10)

    def writer():
        with f.db._lock, f.conn:
            cur = f.conn.execute('UPDATE tasks SET brief=brief WHERE id=?', (f.children[0],))
            assert cur.rowcount == 1
            cur.close()
        return time.monotonic_ns()

    with patch.object(run_step, '_handoff_recovery_parent', blocked):
        worker = asyncio.create_task(_advance(f, 'child'))
        holder = None
        try:
            await asyncio.wait_for(entered.wait(), 40)
            holder = asyncio.create_task(joined_thread(hold))
            await asyncio.wait_for(waiting.wait(), 5)
            wrote = await joined_thread(writer)
            for _ in range(3):
                await asyncio.sleep(.01)
                ticks.append(time.monotonic_ns())
            await worker
        finally:
            release.set()
            await asyncio.gather(worker, *([holder] if holder else []))
    (start, end), = spans
    assert start < wrote < min(ticks) < max(ticks) < end
    assert not f.join_effects and not f.join_reads
    print('BUSY join consumed, writer and loop advanced before release', f.scenario, flush=True)


async def _busy_roster(f: Any) -> None:
    """A timed-out worker holds neither DB nor loop. Restore health before sweeping."""
    from runtime.orchestrator import canonical_roster as roster
    from runtime.infrastructure.async_work import joined_thread
    clock = time.monotonic_ns
    held, release = threading.Event(), threading.Event()
    waiting = asyncio.Event()
    loop = asyncio.get_running_loop()
    actual = roster.canonical_roster
    waits, ticks = [], []
    delivery = _queued_return(f)
    state, attempts = _watermark(f), _attempts(f)

    def hold():
        with actual(f.root):
            held.set()
            assert release.wait(8)

    @contextmanager
    def contender(root, **kwargs):
        if root != f.root:
            with actual(root, **kwargs):
                yield
            return
        assert not f.db._lock._is_owned()
        start = clock()
        loop.call_soon_threadsafe(waiting.set)
        try:
            with actual(root, **kwargs):
                yield
        finally:
            waits.append((start, clock()))

    def competing_writer():
        start = clock()
        with f.db._lock, f.conn:
            acquired = clock()
            with closing(f.conn.execute('UPDATE tasks SET brief=brief WHERE id=?', (f.children[0],))) as cursor:
                assert cursor.rowcount == 1 and f.conn.in_transaction
        return start, acquired, clock()

    async def ticker():
        while not release.is_set():
            ticks.append(clock())
            await asyncio.sleep(0.01)

    worker = asyncio.create_task(joined_thread(hold))
    pulse = asyncio.create_task(ticker())
    try:
        assert await asyncio.to_thread(held.wait, 5)
        with patch.object(roster, 'canonical_roster', contender):
            f.permits.release()
            await asyncio.wait_for(waiting.wait(), 5)
            writer, response = await asyncio.gather(joined_thread(competing_writer),
                f.client.get('/api/v1/orgs/peer/tasks', headers=f.auth))
            requested = clock()
            await _worker_returned(f)
    finally:
        release.set()
        await asyncio.gather(worker, pulse)
    _no_entry(f, state, attempts)
    await _drained(f)
    trace = [r for r in delivery.attachment._return_trace if r[0] == delivery.started]
    print('BUSY', waits, writer, response.status_code, requested, 'ticks', len(ticks),
          'largest gap', max(b-a for a, b in zip(ticks, ticks[1:])), trace, flush=True)
    (start, end), = waits
    assert response.status_code == 200 and response.json()['tasks'] == []
    assert start < writer[0] <= writer[1] < writer[2] <= requested < end
    assert sum(start < tick < end for tick in ticks) >= 2
    assert [row[1:3] for row in trace] == [('select', 'original'), ('put', 'published'),
                                        ('take', 'worker'), ('worker', 'roster')]
    assert not any(row[-1] for row in trace)
    _parked(f)


async def _changed_roster(f: Any) -> None:
    """Change valid manager bytes after preparation, before the real writer."""
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.orchestrator.canonical_roster import canonical_roster
    from runtime.orchestrator.prompt_loader import load_agent_with_revision
    source = f.root / 'org/agents' / (MANAGER + '.md')
    original = source.read_bytes()
    delivery = _queued_return(f)
    state, counts = _watermark(f), _attempts(f)
    commit = TaskInvocation._commit_local
    attempted = []

    def drift(owner, ctx=None):
        assert owner.task.id == f.parent and owner.prepare_complete and not owner.admitted
        assert not f.db._lock._is_owned()
        with canonical_roster(f.root):
            assert source.read_bytes() == original
            source.write_bytes(original + b'\n')
            current, digest = load_agent_with_revision(f.org.orchestrator._paths, MANAGER)
            assert current.team == owner.task.team and bytes.fromhex(digest) != delivery.roster
        attempted.append(owner)
        return commit(owner, ctx)

    try:
        with patch.object(TaskInvocation, '_commit_local', drift):
            f.permits.release()
            await _worker_returned(f)
    finally:
        with canonical_roster(f.root):
            source.write_bytes(original)
    assert source.read_bytes() == original
    owner, = attempted
    trace = [r for r in delivery.attachment._return_trace if r[0] == delivery.started]
    assert not owner.admitted and not owner.commit_unknown and not owner.launch_observed
    assert trace[-1][1:3] == ('writer', 'owner') and not trace[-1][-1]
    _no_entry(f, state, counts)
    print('ROSTER changed, writer refused and bytes restored', trace[-1], flush=True)


def _reason_canaries(f: Any) -> None:
    """Exercise selection under repeated read failures without recording their text."""
    bridge = f.org.orchestrator._workflow_continuation
    trace = bridge._return_trace
    before = _attempts(f), _watermark(f)
    with f.db.coherent_read_view() as conn:
        last = conn.execute('SELECT max(id) FROM audit_log').fetchone()[0]

    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError('private query canary')

    with patch.object(sequential_initiator, 'observe_dependencies', side_effect=unavailable) as observed:
        for _ in range(132):
            try:
                bridge.ordinary_delivery(f.parent)
            except sqlite3.OperationalError as exc:
                assert str(exc) == 'private query canary'
            else:
                raise AssertionError('selection accepted unavailable evidence')
    assert observed.call_count == 132 and len(trace) == trace.maxlen == 128
    assert len({row[0] for row in trace}) == 128
    for start, phase, reason, elapsed, committed in trace:
        assert type(start) is type(elapsed) is int and elapsed >= 0
        assert (phase, reason, committed) == ('select', 'database', False)
    assert before == (_attempts(f), _watermark(f))
    with f.db.coherent_read_view() as conn:
        assert conn.execute('SELECT max(id) FROM audit_log').fetchone()[0] == last
    print('REASON 132 refusals, 128 bounded labels, no audit change', flush=True)


async def _fault(f: Any) -> None:
    """One SQLite failure on the decisive ordinary join read, after real submit."""
    from runtime.orchestrator import workflow_continuation
    # The combined reader replaces the second, decisive pre-fix barrier.
    combined = hasattr(workflow_continuation, 'delegated_entry')
    boundary = 'delegated_entry' if combined else 'ordinary_children'
    children = getattr(workflow_continuation, boundary)
    observe = sequential_initiator.observe_dependencies
    failures, answers = [], []

    def unavailable(conn: sqlite3.Connection, db: Any, task_id: str, **kwargs: Any) -> Any:
        if task_id == f.parent and not failures:
            failures.append(task_id)
            raise sqlite3.OperationalError('private dependency read')
        return observe(conn, db, task_id, **kwargs)

    def guarded(orch: Any, task: Any, **kwargs: Any) -> Any:
        if task.id != f.parent or failures or (combined and not kwargs.get('admission')):
            return children(orch, task, **kwargs)
        with patch.object(sequential_initiator, 'observe_dependencies', unavailable):
            result = children(orch, task, **kwargs)
        answers.append(result)
        return result

    with patch.object(workflow_continuation, boundary, guarded):
        if f.scale is not None:
            f.clock.append(('permit', f.parent, time.monotonic_ns()))
        f.permits.release()
        assert await asyncio.wait_for(f.retired.get(), 45) == f.parent
    assert failures == [f.parent] and answers == ([(False, None)] if combined else [None])
    assert not f.errors


def _watermark(f: Any) -> dict:
    with closing(_reader(f)) as reader:
        reader.execute('BEGIN')
        state = {name: [list(row) for row in reader.execute(sql)] for name, sql in {
            'tasks': 'SELECT id,assigned_agent,status,block_kind,current_session_id,orchestration_step_count,'
                     'revision_count FROM tasks ORDER BY id',
            'results': 'SELECT id,task_id,agent,session_id FROM task_results ORDER BY id',
            'starts': "SELECT id,task_id,agent FROM audit_log WHERE action IN "
                      "('session_start','session_end','orchestration_step') ORDER BY id",
            'bindings': 'SELECT binding_id FROM authority_policy_v2_session_bindings ORDER BY binding_id',
            'deliveries': 'SELECT * FROM workflow_seq_inbox_deliveries ORDER BY 1,2,3',
            'inbox': 'SELECT notification_id FROM workflow_seq_inbox ORDER BY 1',
            'spent': 'SELECT notification_id FROM workflow_seq_consumed_notifications ORDER BY 1',
            'runs': 'SELECT id,state FROM workflow_seq_runs ORDER BY 1',
            'visits': 'SELECT id,state FROM workflow_seq_visits ORDER BY 1',
        }.items()}
        raw, = reader.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                              (getattr(f, 'outer', f.parent),)).fetchone()
        state['journal'] = json.loads(raw)['entries']
        return state


async def _cancel_publication(f: Any) -> None:
    """The cancelled sweep must retain its attachment through the real loop put."""
    from runtime.daemon.org_state import _OrgBusyError

    loop = asyncio.get_running_loop()
    entered, release = asyncio.Event(), threading.Event()
    reserve = f.queue._reserve_bounded_enqueue
    before = _attempts(f)
    key = f.org.slug, f.parent

    def gated(slug, task, **kwargs):
        won = reserve(slug, task, **kwargs)
        if won and (slug, task) == key:
            assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(15)
        return won

    with patch.object(f.queue, '_reserve_bounded_enqueue', gated):
        sweep = asyncio.create_task(sweep_sequential(f.org, f.queue, publish=True))
        try:
            await asyncio.wait_for(entered.wait(), 10)
            assert sweep.cancel()
            await asyncio.sleep(0)
            assert not sweep.done() and sweep in f.org._runner_tasks
            assert f.queue._admission_reservations == {key} and _attempts(f) == before
            try:
                f.org._assert_runners_idle()
            except _OrgBusyError as exc:
                assert str(exc) == 'active_runners_in_flight'
            else:
                raise AssertionError('attachment close allowed before native retirement')
        finally:
            release.set()
            try:
                await asyncio.wait_for(sweep, 20)
            except asyncio.CancelledError:
                assert sweep.cancelled()
    assert sweep.cancelled() and sweep not in f.org._runner_tasks
    f.org._assert_runners_idle()
    _idle(f)
    assert _queued_return(f).repair and f.queue._pending_counts[key] == 1
    assert _attempts(f) == (before[0] + 1, *before[1:]) and _watermark(f) == f.baseline
    print('JOINED cancelled sweep, one published repair before retirement', flush=True)


async def _periodic(f: Any) -> None:
    for _ in range(2):
        await sweep_sequential(f.org, f.queue, publish=True)
        await discover_pause_work(f.org, f.queue)


def _queued_return(f: Any) -> Any:
    (slug, task, metadata), = f.queue._queue._queue
    assert (slug, task) == (f.org.slug, f.parent)
    delivery = metadata['ordinary_return']
    assert f.queue.ordinary_pending(slug, task, delivery)
    assert not f.queue.untagged_pending(slug, task)
    return delivery


async def _worker_returned(f: Any) -> None:
    assert await asyncio.wait_for(f.retired.get(), 40) == f.parent
    if f.errors:
        raise f.errors[0]


def _no_entry(f: Any, state: dict, attempts: tuple, *, puts: int = 0, takes: int = 1) -> None:
    assert _watermark(f) == state
    assert _attempts(f) == (attempts[0] + puts, attempts[1] + takes, *attempts[2:])


async def _defer_original(f: Any) -> Any:
    """Hold only the real selection writer's busy interval. No settings write."""
    from runtime.daemon.routes.agents import _SelectionWrite
    original = _queued_return(f)
    assert not original.repair
    before = _watermark(f), _attempts(f)
    selection = _SelectionWrite(f.org, MANAGER, None)
    selection.begin()
    try:
        f.permits.release()
        await _worker_returned(f)
    finally:
        selection.retire()
        selection.settled.set()
    await _drained(f)
    _no_entry(f, *before)
    moves = f.org.orchestrator._team_moves
    (task_id, metadata), = moves._released_task_notifications()
    assert task_id == f.parent and metadata['ordinary_return'] is original
    assert not moves._reservations
    return original


async def _publisher(f: Any, repair: bool) -> None:
    if repair:
        await sweep_sequential(f.org, f.queue, publish=True)
    else:
        await asyncio.to_thread(f.org.orchestrator.redeliver_team_move_tasks)


async def _pending_race(f: Any) -> None:
    """Both publishers attempt the exact slot while the winner has reserved it."""
    original = await _defer_original(f)
    moves = f.org.orchestrator._team_moves
    reserve = f.queue._reserve_bounded_enqueue
    entered, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    outcomes = []

    def gated(slug: str, task: str, **kwargs: Any) -> bool:
        won = reserve(slug, task, **kwargs)
        if task == f.parent:
            outcomes.append(won)
            if won:
                assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
                loop.call_soon_threadsafe(entered.set)
                assert release.wait(15)
        return won

    with patch.object(f.queue, '_reserve_bounded_enqueue', gated):
        winner = asyncio.create_task(_publisher(f, f.expect_repair))
        try:
            await asyncio.wait_for(entered.wait(), 10)
            assert f.queue._admission_reservations == {(f.org.slug, f.parent)}
            await _publisher(f, not f.expect_repair)
            await discover_pause_work(f.org, f.queue)
            assert not f.queue._queue.qsize() and outcomes == [True, False, False], outcomes
            assert moves._released_task_notifications()[0][1]['ordinary_return'] is original
        finally:
            release.set()
            await winner
    assert not f.queue._admission_reservations
    f.winner = _queued_return(f)
    assert f.winner.pending_key == original.pending_key and f.winner.repair == f.expect_repair
    assert (f.winner is original) != f.expect_repair
    assert bool(moves._released_task_notifications()) == f.expect_repair
    await _periodic(f)
    assert _queued_return(f) is f.winner
    await _advance(f, f.ending)
    f.winning_batch = f.batch.call_args
    if f.expect_repair:
        # Refused move publication retained the real notification. A fresh
        # redelivery of that same item after the winner must do nothing.
        before = _watermark(f), _attempts(f)
        await _publisher(f, False)
        assert _queued_return(f) is original
        f.permits.release()
        await _worker_returned(f)
        _no_entry(f, *before, puts=1)
    assert not moves._released_task_notifications()
    print('COLLISION pending', f.mode, outcomes, flush=True)


def _peer_stage(f: Any) -> None:
    """A second WAL writer wins either immediately before or after the native claim."""
    from runtime.infrastructure.database import Database

    action = 'authority_policy_v2_result_stage'
    dense = f.scenario.startswith('dense-')
    _, route, outcome = f.scenario.split('-')
    dirty = route in ('dirty', 'malformed')
    miss = outcome == 'miss'
    if dense:
        # Y: foreign physical task, real physical agent. Only the JSON task
        # and the physical agent can complete the final matching tuple.
        scope, agent, _, raw, _ = f.last_pair[miss]
        payload = json.loads(raw)
        assert (scope != f.parent and agent == MANAGER and payload['manager_agent'] != MANAGER
                and (payload['root_task_id'] == f.parent) != miss)
    else:
        # X: the other contradictory direction. Avoid any result/attempt hit.
        scope, agent = f.parent, 'foreign'
        payload = dict(result_id=-71, manager_session_id=f.previous + ('!' if miss else ''),
                       root_task_id='elsewhere', manager_agent=MANAGER)
    assert not f.db._lock._is_owned() and not f.conn.in_transaction
    with ExitStack() as stack:
        if dirty:
            c = stack.enter_context(closing(sqlite3.connect(f.db_path, timeout=0)))
        else:
            peer = stack.enter_context(closing(Database(f.db_path)))
            stack.enter_context(peer._lock)
            c = peer._conn
        assert c.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
        c.execute('BEGIN IMMEDIATE').close()
        prior = c.execute('SELECT max(id) FROM audit_log').fetchone()[0]
        if dirty:
            key = f.covered
            raw = b'{"result_id":-71,"result_id":-71}' if route == 'malformed' and not miss else json.dumps(payload)
            with closing(c.execute('UPDATE audit_log SET task_id=?,agent=?,payload=? WHERE id=?',
                                   (scope, agent, raw, key))) as cur:
                assert cur.rowcount == 1
            assert c.execute('SELECT max(id) FROM audit_log').fetchone()[0] == prior
        else:
            key = peer.insert_audit_log_uncommitted(scope, agent, action, payload)
            assert key > prior
        lookup = 'SELECT a.task_id,a.agent,a.payload,p.state FROM audit_log a JOIN ordinary_stage_proof p USING(id) WHERE id=?'
        pair = tuple(c.execute(lookup, (key,)).fetchone())
        assert pair == (scope, agent, raw if dirty else json.dumps(payload), 2 if dirty else 0)
        with closing(_reader(f)) as reader:
            before = reader.execute(lookup, (key,)).fetchone()
            assert before is None if not dirty else before[-1] == 0
            if outcome == 'rollback':
                c.rollback()
            else:
                c.commit()
            assert reader.execute(lookup, (key,)).fetchone() == (before if outcome == 'rollback' else pair)
            if dense:
                assert reader.execute(*f.volumes).fetchone() == f.volume
                assert reader.execute('SELECT max(id) FROM ordinary_stage_proof').fetchone() == (key,)
    _peer_oracle(f)
    print('LATE committed' if outcome != 'rollback' else 'LATE rollback', f.mode, key, pair[-1], flush=True)


def _peer_oracle(f: Any) -> None:
    with closing(_reader(f)) as reader:
        result, = reader.execute('SELECT id FROM task_results WHERE task_id=? AND session_id=?',
                                 (f.parent, f.previous)).fetchone()
    allowed = f.scenario.endswith(('-miss', '-rollback'))
    row = authenticated_omitted_result(f.db, task_id=f.parent, agent=MANAGER, result_id=result)
    assert (row is not None) == allowed, (f.mode, allowed)
    if row is not None:
        assert row['id'] == result and row['session_id'] == f.previous


def _late_writer(stack: ExitStack, f: Any) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation

    commit = TaskInvocation._commit_local
    f.late = []

    def ordered(owner: Any, ctx: Any = None) -> bool:
        assert owner.task.id == f.parent and owner.prepare_complete and not owner.admitted
        assert not f.db._lock._is_owned() and not owner.orch._team_moves.gate._is_owned()
        assert not f.queue._admission_lock._is_owned() and owner.metadata['ordinary_return'] is f.deliveries[-1]
        f.late.append(owner)
        if not f.scenario.endswith('-reverse'):
            _peer_stage(f)
        won = commit(owner, ctx)
        if f.scenario.endswith('-reverse'):
            assert won and owner.admitted
            with closing(_reader(f)) as reader:
                assert reader.execute('SELECT current_session_id,orchestration_step_count FROM tasks WHERE id=?',
                                      (f.parent,)).fetchone() == (owner.session_id, f.step + 1)
            _peer_stage(f)
        return won

    stack.enter_context(patch.object(TaskInvocation, '_commit_local', ordered))


async def _stage_veto(f: Any) -> None:
    state, attempts = _watermark(f), _attempts(f)
    before = len(f.stage_reads)
    if f.phase == 'intact':
        f.permits.release()
        await _worker_returned(f)
        await _drained(f)
        owner, = f.late
        assert before <= f.writer_start < f.writer_end
        assert all(not r[-1] for r in f.stage_reads[before:f.writer_start])
        before = f.writer_start
        assert owner.prepare_complete and not owner.admitted and not owner.attempt_committed
        assert f.org.sessions.get_by_session(owner.session_id) is None
        _no_entry(f, state, attempts)
    else:
        await _periodic(f)
        _no_entry(f, state, attempts, takes=0)
    _idle(f)
    _peer_oracle(f)
    reads = f.stage_reads[before:]
    assert reads and not f.errors
    for seeks, dirty, raw, delta, used, target, failure in reads:
        assert failure == ('ValueError' if '-malformed-' in f.scenario else 'ordinary_stage_conflict'), failure
        if f.scenario.startswith(('peer-dirty-', 'peer-malformed-')):
            assert len(seeks) == 8 and len(dirty) == raw == 1
        else:
            assert len(seeks) == (6 if f.scenario.startswith('dense-') else 7) and not dirty and not raw
    _check_stage_queries(f, veto=True)
    print('LATE veto', f.mode, 'no claim or input', len(reads), flush=True)


async def _taken_race(f: Any) -> None:
    """Admit two real consumers up to prepare. Release one at each boundary."""
    from runtime.orchestrator import task_pause
    from runtime.orchestrator.task_pause import TaskInvocation
    prepare, commit = TaskInvocation.prepare, TaskInvocation._commit_local
    admission = task_pause.eligible
    compared = []
    loop = asyncio.get_running_loop()
    gates = [threading.Event(), threading.Event()]
    ready = [asyncio.Event(), asyncio.Event()]
    writing, proceed = asyncio.Event(), threading.Event()
    f.at_input, f.continue_input = asyncio.Event(), asyncio.Event()
    owners = {}
    first = f.expect_repair

    def before_prepare(owner: Any) -> None:
        repair = owner.metadata['ordinary_return'].repair
        assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
        owners[repair] = owner
        loop.call_soon_threadsafe(ready[repair].set)
        assert gates[repair].wait(30)
        prepare(owner)

    def before_writer(owner: Any, ctx: Any = None) -> bool:
        if owner is owners[first]:
            assert not f.db._lock._is_owned() and not owner.orch._team_moves.gate._is_owned()
            loop.call_soon_threadsafe(writing.set)
            assert proceed.wait(12)
        return commit(owner, ctx)

    def deciding(orch: Any, task: Any, **kwargs: Any) -> bool:
        loser = kwargs.get('invocation')
        if (f.scenario != 'prepared' or not loser or loser is not owners.get(not first)
                or not kwargs.get('manager')):
            return admission(orch, task, **kwargs)
        winner = owners[first]
        assert task.id == f.parent and f.db._lock._is_owned() and f.conn.in_transaction
        assert writing.is_set() and not proceed.is_set() and not loser.journal_entered
        row = loser.store.row_uncommitted(f.parent)
        active, = [e for e in row['journal']['entries'] if e['task_id'] == f.parent]
        assert active['phase'] == 'prepared' and active['id'] == winner.identity != loser.identity
        assert active['session_id'] == winner.session_id != loser.session_id
        assert row['generation'] == active['generation'] == loser.metadata['ordinary_return'].identity[12]
        writes = f.conn.total_changes
        accepted = admission(orch, task, **kwargs)
        assert not accepted and loser.return_reason == 'producer' and f.conn.total_changes == writes
        compared.append(loser)
        print('COLLISION prepared owner veto before staging', f.mode, winner.session_id, flush=True)
        return accepted

    with patch.object(TaskInvocation, 'prepare', before_prepare), patch.object(
            TaskInvocation, '_commit_local', before_writer), patch.object(task_pause, 'eligible', deciding):
        try:
            for repair in (False, True):
                if repair:
                    await _periodic(f)
                assert _queued_return(f).repair == repair
                f.permits.release()
                await asyncio.wait_for(ready[repair].wait(), 10)
            assert len(f.deliveries) == 2 and f.deliveries[0].pending_key == f.deliveries[1].pending_key
            f.winner = f.deliveries[first]
            gates[first].set()
            await asyncio.wait_for(writing.wait(), 12)
            assert owners[first].prepare_complete and not owners[first].admitted
            if f.scenario == 'prepared':
                gates[not first].set()
                await _worker_returned(f)
            proceed.set()
            if f.scenario == 'live':
                await asyncio.wait_for(f.at_input.wait(), 12)
                gates[not first].set()
                await _worker_returned(f)
                assert owners[first].admitted and f.handles[owners[first].session_id].poll() is None
                f.continue_input.set()
            await _worker_returned(f)
            f.winning_batch = f.batch.call_args
            if f.scenario == 'late':
                gates[not first].set()
                await _worker_returned(f)
        finally:
            for gate in gates:
                gate.set()
            proceed.set()
            f.continue_input.set()
    loser = owners[not first]
    assert compared == ([loser] if f.scenario == 'prepared' else [])
    assert not loser.journal_entered
    assert not loser.reserve_entered and not loser.prepare_complete and not loser.admitted
    assert owners[first].admitted and owners[first].session_id == f.entries[-1][2]
    print('COLLISION taken', f.mode, 'loser never prepared', flush=True)


async def _resume_collision(f: Any) -> None:
    from runtime.orchestrator.task_pause import discover_root_pause_work
    store = f.db._task_pause_store
    if f.loss == 'repair':
        await _advance(f, 'loss', drop=True)
        await _periodic(f)
    stale = _queued_return(f)
    assert stale.repair == (f.loss == 'repair') and stale.identity[12] == 0
    before = _watermark(f), _attempts(f)

    def control() -> tuple:
        with closing(_reader(f)) as reader:
            return reader.execute('SELECT generation,release_pending_generation FROM task_pause_controls '
                                  'WHERE root_task_id=?', (f.parent,)).fetchone()

    for generation in (0, 2):
        assert store.control(f.parent, held=True, expected_generation=generation,
                             actor='founder', sessions=f.org.sessions)
        await _periodic(f)
        assert _queued_return(f) is stale
        assert store.control(f.parent, held=False, expected_generation=generation + 1,
                             actor='founder', sessions=f.org.sessions)
        assert await discover_root_pause_work(f.org, f.queue, f.parent, generation + 2)
        assert control() == (generation + 2, generation + 2)
        assert _queued_return(f) is stale
    f.permits.release()
    await _worker_returned(f)
    _no_entry(f, *before)
    assert control() == (4, 4)
    await _drained(f)
    observe = sequential_initiator.observe_dependencies
    faults = []

    def unavailable(conn: sqlite3.Connection, db: Any, task_id: str, **kwargs: Any) -> Any:
        if task_id == f.parent:
            faults.append(task_id)
            raise sqlite3.OperationalError('private resume dependency read')
        return observe(conn, db, task_id, **kwargs)

    with patch.object(sequential_initiator, 'observe_dependencies', unavailable):
        assert await discover_root_pause_work(f.org, f.queue, f.parent, 4)
    assert faults == [f.parent] and control() == (4, 4)
    _no_entry(f, *before)
    # A publisher has been selected, but has yet to put anything on the
    # loop. Resume may acknowledge only after the real pending slot exists.
    reserved, release = asyncio.Event(), threading.Event()
    reserve = f.queue._reserve_bounded_enqueue
    loop = asyncio.get_running_loop()

    def gated(slug: str, task: str, **kwargs: Any) -> bool:
        won = reserve(slug, task, **kwargs)
        if task == f.parent and won:
            loop.call_soon_threadsafe(reserved.set)
            assert release.wait(15)
        return won

    with patch.object(f.queue, '_reserve_bounded_enqueue', gated):
        publisher = asyncio.create_task(_publisher(f, True))
        try:
            await asyncio.wait_for(reserved.wait(), 12)
            assert await discover_root_pause_work(f.org, f.queue, f.parent, 4)
            assert not f.queue._pending_counts and control() == (4, 4)
        finally:
            release.set()
            await publisher
    assert control() == (4, 4)
    f.winner = _queued_return(f)
    assert await discover_root_pause_work(f.org, f.queue, f.parent, 4)
    assert _queued_return(f) is f.winner
    f.expect_repair = True
    assert f.winner.identity[12] == 4 and control() == (4, None)
    await _advance(f, f.ending)
    f.winning_batch = f.batch.call_args
    print('COLLISION resume', f.mode, 'generation 4', flush=True)


def _observe_mail_reads(stack, f):
    # Observe the actual bounded query in the very view that determines
    # pending work. A second inbox read could race the late notification.
    observe = sequential_initiator.observe_dependencies
    f.mail_reads = []
    f.event_reads = []

    def record(conn, db, task_id, **kwargs):
        if db is not f.db or task_id != getattr(f, 'parent', None):
            return observe(conn, db, task_id, **kwargs)
        assert conn.in_transaction and db._lock._is_owned()
        selected = []

        def trace(sql):
            if 'LIMIT 257' in sql and 'FROM tasks ' in sql and 'workflow_seq_runs' in sql:
                selected.append(sql.startswith('SELECT rowid FROM tasks '))

        with db.observe_trace(trace) as reader:
            value = observe(conn, db, task_id, **kwargs)
        assert not reader.failed
        if value is not None and selected:
            if kwargs.get('capture_event') and 'event_owner' in value:
                f.event_reads.append((value['event_owner'], any(selected)))
            kind = ('control' if value['continuation_result_id'] is not None else
                    'mail' if value['pending'] else 'unfinished' if value['has_unfinished'] else 'clear')
            f.mail_reads.append((kind, any(selected)))
        return value

    stack.enter_context(patch.object(sequential_initiator, 'observe_dependencies', record))


async def _mail_wait(f, sid, prompt):
    """Finish another admitted member only after observing the first real page."""
    page = f.pages[sid]
    notice, = page['notifications']
    key = notice['notification_id']
    rendered = prompt.split('Workflow events (stored delivery for this session):\n', 1)[1]
    with closing(_reader(f)) as reader:
        number, = reader.execute('SELECT rowid FROM workflow_seq_runs WHERE id=?', (notice['run_id'],)).fetchone()
    display = dict(notice, run_number=number, display_id=f'RUN-{number}')
    assert json.loads(rendered.splitlines()[0])['page'] == dict(page, notifications=[display])
    assert f.snapshots.count(sid) == 1 and f.handles[sid].poll() is None
    owner, = [v for v in f.commits if v.session_id == sid]
    assert owner.admitted and 'ordinary_return' not in owner.metadata
    assert _unread(f) == [key]
    if not f.delivered:
        assert key == f.first_notice and sid != f.aborted
        f.release_last.set()
        await asyncio.wait_for(f.last_retired.wait(), 12)
        assert f.entries[-1][:2] == ('finalize', f.last_visit)
        assert len(_unread(f)) == 2
        f.second_notice, = set(_unread(f)) - {key}
        assert f.second_notice not in prompt
    else:
        assert key == f.second_notice and f.delivered == [f.first_notice]
    with f.db.coherent_read_view() as conn:
        assert sequential_initiator.delivered_page(conn, f.parent, MANAGER, sid) == page
    f.delivered.append(key)
    print('MAIL before explicit spend', sid, key, _unread(f), flush=True)
    return dict(action='workflow_wait', run_ids=[notice['run_id']], consume_notifications=[key])


def _unread(f):
    state = _watermark(f)
    return [key for key, in state['inbox'] if [key] not in state['spent']]


async def _abort_delivery(f):
    from runtime.orchestrator.task_pause import DeferredRootPause
    store = f.db._task_pause_store
    save = store.save_journal_uncommitted
    state, counts = _watermark(f), _attempts(f)
    tentative = []
    moves = f.org.orchestrator._team_moves
    retained = set(moves._reservations)
    active = f.org.sessions.iter_active()
    assert f.org.sessions.get_by_session(f.last_sid) == (f.last_visit, MANAGER)

    def abort(row):
        save(row)
        for entry in row['journal']['entries']:
            if entry['task_id'] != f.parent or entry['phase'] != 'possible_launch':
                continue
            sid = entry['session_id']
            assert f.db._lock._is_owned() and f.conn.in_transaction
            assert f.org.sessions.get_by_session(sid) is None
            identity = f.conn.execute('SELECT current_session_id,orchestration_step_count,block_kind FROM tasks '
                                      'WHERE id=?', (f.parent,)).fetchone()
            assert tuple(identity) == (sid, 5, None)
            binding, = f.conn.execute('SELECT binding_id FROM authority_policy_v2_session_bindings '
                                      'WHERE manager_session_id=?', (sid,))
            assert binding[0]
            starts = f.conn.execute("SELECT payload FROM audit_log WHERE task_id=? AND action='session_start'",
                                    (f.parent,)).fetchall()
            assert [json.loads(r[0])['session_id'] for r in starts].count(sid) == 1
            delivered, = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox_deliveries '
                                        'WHERE session_id=?', (sid,))
            assert delivered[0] == f.first_notice
            before = _watermark(f)
            assert all(before[k] == v for k, v in state.items() if k != 'journal')
            assert not any(e['task_id'] == f.parent and e['phase'] == 'possible_launch' for e in before['journal'])
            tentative.append(sid)
            print('MAIL tentative claim, binding, start and delivery', sid, delivered[0], flush=True)
            raise DeferredRootPause('private precommit rollback')

    with patch.object(store, 'save_journal_uncommitted', abort):
        f.permits.release()
        await _worker_returned(f)
    f.aborted, = tentative
    assert f.snapshots[-1] == f.aborted and f.claims[-1] == (f.parent, 'in_progress', 'delegated', 5)
    assert _watermark(f) == state and f.org.sessions.iter_active() == active
    # The prelaunch rollback leaves the notice due. The actual outer
    # settlement retries workflow publication even before the next sweep.
    print('MAIL rollback counters', counts, _attempts(f), flush=True)
    assert _attempts(f) == (counts[0]+1, counts[1]+1, counts[2], counts[3]+1, counts[4], counts[5]+1)
    assert f.queue.untagged_pending('scratch', f.parent)
    assert f.wake.call_args.args == (f.parent,) and f.wake.call_args.kwargs.get('settlement')
    assert f.aborted not in f.handles and set(moves._reservations) == retained
    print('MAIL rollback verified', f.aborted, _unread(f), flush=True)


async def _later_mail(f, old, release, delayed, put_allowed, taken, allowed):
    """Both entry visits have been published. Keep the stale reservation until finalization."""
    assert f.entries[-1][:2] == ('mail-start', f.parent)
    queue = f.queue
    for node in ('develop', 'review', 'qa'):
        for _ in range(2):
            assert queue._queue.qsize() == 2
            f.permits.release()
            task = await asyncio.wait_for(f.retired.get(), 15)
            if f.errors:
                raise f.errors[0]
            assert f.entries[-1][:2] == (node, task)
    first, second = list(queue._queue._queue)
    f.first_visit, f.last_visit = first[1], second[1]
    assert f.first_visit != f.last_visit and not _unread(f)
    f.release_last, f.last_retired = asyncio.Event(), asyncio.Event()
    f.permits.release()
    await asyncio.wait_for(taken.wait(), 10)
    put_allowed.set()
    await delayed
    allowed.set()
    assert await asyncio.wait_for(f.retired.get(), 15) == f.first_visit
    if f.errors:
        raise f.errors[0]
    assert f.entries[-1][:2] == ('finalize', f.first_visit)
    f.first_notice, = _unread(f)
    assert observation(f.db, f.parent)['pending']
    assert queue._queue.qsize() == 2
    f.permits.release()  # Gate at live input so the second visit is no longer rediscoverable.
    await asyncio.wait_for(f.last_taken.wait(), 5)
    assert _queued_return(f) is old
    before = _watermark(f), _attempts(f)
    release[old.repair].set()
    f.permits.release()
    await _worker_returned(f)
    _no_entry(f, *before)
    assert [r[1:3] for r in old.attachment._return_trace if r[0] == old.started][-1] == ('worker', 'owner')
    print('MAIL stale refused', f.loss, f.first_notice, flush=True)
    f.delivered = []
    for turn in range(3):
        await _periodic(f)
        print('MAIL sweep', turn, [item[1] for item in queue._queue._queue], _unread(f), flush=True)
        assert queue._queue.qsize() == 1 and queue.untagged_pending('scratch', f.parent)
        if turn == 0:
            if f.scenario == LATE_EVENT:
                # Intentional deferral while the last visit still owns capacity.
                from runtime.infrastructure.task_pause_controls import JournalCapacity
                store = f.db._task_pause_store
                price = store.price_uncommitted
                denied = []

                def busy(row, **kw):
                    if row['journal']['entries'][-1]['task_id'] == f.parent:
                        denied.append(f.parent)
                        raise JournalCapacity
                    return price(row, **kw)

                before = _watermark(f)
                with patch.object(store, 'price_uncommitted', busy):
                    f.permits.release()
                    await _worker_returned(f)
                assert denied == [f.parent] and before == _watermark(f)
                assert f.org.sessions.get_by_session(f.last_sid) == (f.last_visit, MANAGER)
                assert not any(e['action'] == 'task_native_launch_boundary' and e['payload']['kind'] == 'refused'
                               for e in f.db.get_audit_logs(f.parent))
                await _periodic(f)
                print('REFUSAL shared capacity deferred without debit', flush=True)
            await _abort_delivery(f)
            continue
        f.permits.release()
        if turn == 1:
            first = await asyncio.wait_for(f.retired.get(), 15)
            if f.errors:
                raise f.errors[0]
            assert first == f.last_visit
            f.last_retired.set()
        await _worker_returned(f)
        assert f.entries[-1][:2] == ('mail-wait', f.parent)
        _settled(f, f.entries[-1][2])
        assert _unread(f) == ([f.second_notice] if turn == 1 else [])
        if f.scenario == LATE_EVENT:
            assert turn == 1 and f.delivered == [f.first_notice]
            f.purpose = _event_identity(f)
            assert f.purpose[3] and f.purpose[4] == (f.second_notice,)
            assert not f.org.orchestrator._team_moves._reservations
            await _refusals(f, f.parent)
            return
    assert f.delivered == [f.first_notice, f.second_notice]
    assert queue._queue.qsize() == 1 and queue.untagged_pending('scratch', f.parent)
    f.previous, f.step = f.entries[-1][2], 6
    await _advance(f, f.ending)
    assert len(f.children) == 1 and not f.errors and f.retired.empty()
    paths = set(f.mail_reads)
    print('MAIL membership acquisition', sorted(paths), flush=True)
    assert {('mail', False), ('control', False), ('clear', True)} <= paths
    assert all(kind == 'clear' or not fast for kind, fast in paths), ('ordinary read for event', paths)


async def _next_delegation(f: Any) -> None:
    """Delay N's put or its taken item across a real identical delegation."""
    mail = f.phase == 'mail'
    pending = mail or f.scenario == 'next-pending'
    old_repair = f.loss == 'repair'
    f.expect_repair = not old_repair
    if mail:
        f.actions[:0] = ['mail-start', 'mail-wait', 'mail-wait']
        f.last_taken = asyncio.Event()
    else:
        f.actions.insert(0, 'delegate')
    queue = f.queue
    old = None
    if pending and not old_repair:
        old = await _defer_original(f)
    loop = asyncio.get_running_loop()
    submit, enqueue = queue._consume, queue.enqueue
    taken = [asyncio.Event(), asyncio.Event()]
    release = [asyncio.Event(), asyncio.Event()]
    before_put, put_allowed = asyncio.Event(), threading.Event()
    child_taken, child_allowed = asyncio.Event(), asyncio.Event()
    delayed = None

    async def after_take(dispatcher: Any, item: tuple) -> None:
        delivery = (item[2] or {}).get('ordinary_return')
        if delivery is not None:
            taken[delivery.repair].set()
            await asyncio.wait_for(release[delivery.repair].wait(), 40)
        elif item[1] in f.children or mail and item[1] == getattr(f, 'first_visit', None):
            child_taken.set()
            await asyncio.wait_for(child_allowed.wait(), 15)
        await submit(dispatcher, item)

    def before_submit(slug: str, task: str, *, metadata: dict | None = None) -> None:
        nonlocal old
        delivery = (metadata or {}).get('ordinary_return')
        if delivery and delivery.repair == old_repair and not before_put.is_set():
            assert not queue._admission_lock._is_owned() and not f.db._lock._is_owned()
            assert old is None or old is delivery
            old = delivery
            loop.call_soon_threadsafe(before_put.set)
            assert put_allowed.wait(30)
        enqueue(slug, task, metadata=metadata)

    with ExitStack() as stack:
        stack.enter_context(patch.object(queue, '_consume', after_take))
        try:
            for repair in (False, True):
                if pending and repair == old_repair:
                    continue
                if repair:
                    await _publisher(f, True)
                item = _queued_return(f)
                assert item.repair == repair
                if repair == old_repair:
                    old = item
                else:
                    f.winner = item
                f.permits.release()
                await asyncio.wait_for(taken[repair].wait(), 10)
            if pending:
                stack.enter_context(patch.object(queue, 'enqueue', before_submit))
                delayed = asyncio.create_task(_publisher(f, old_repair))
                await asyncio.wait_for(before_put.wait(), 10)
                assert queue._admission_reservations == {(f.org.slug, f.parent)}
            assert old.pending_key == f.winner.pending_key and old.repair != f.winner.repair
            release[f.expect_repair].set()
            await _worker_returned(f)
            if mail:
                _settled(f, f.entries[-1][2])
                await _later_mail(f, old, release, delayed, put_allowed, child_taken, child_allowed)
                return
            assert f.entries[-1][:2] == ('delegate', f.parent)
            _settled(f, f.entries[-1][2])
            prior = f.db.get_task(f.children[0])
            fresh = f.db.get_task(f.children[1])
            assert prior.id != fresh.id and prior.brief == fresh.brief == 'ordinary work'
            assert prior.assigned_agent == fresh.assigned_agent == WORKER
            parent = f.db.get_task(f.parent)
            assert parent.current_session_id == f.entries[-1][2] and parent.orchestration_step_count == f.step + 1
            f.previous, f.step = parent.current_session_id, parent.orchestration_step_count
            assert queue._queue.qsize() == 1
            f.permits.release()
            await asyncio.wait_for(child_taken.wait(), 10)
            if pending:
                put_allowed.set()
                await delayed
                assert _queued_return(f) is old
            child_allowed.set()
            assert await asyncio.wait_for(f.retired.get(), 40) == fresh.id
            assert not f.errors and f.entries[-1][:2] == ('child', fresh.id)
            _settled(f, f.entries[-1][2])
            assert f.db.get_task(fresh.id).status == 'completed'
            assert any(call.args[1] == fresh.id for call in f.child_wake.call_args_list)
            assert queue._queue.qsize() == 1 and not queue._admission_reservations
            assert (_queued_return(f) is old) == pending
            before = _watermark(f), _attempts(f)
            release[old_repair].set()
            if pending:
                f.permits.release()
            await _worker_returned(f)
            _no_entry(f, *before, takes=int(pending))
        finally:
            for gate in release:
                gate.set()
            child_allowed.set()
            if hasattr(f, 'release_last'):
                f.release_last.set()
                f.last_retired.set()
            put_allowed.set()
            if delayed is not None:
                await delayed
    if pending:
        await _periodic(f)
    f.winner = _queued_return(f)
    f.expect_repair = pending
    assert f.winner.pending_key != old.pending_key and f.winner.identity[11][0] == fresh.id
    assert not f.org.orchestrator._team_moves._released_task_notifications()
    await _advance(f, f.ending)
    f.winning_batch = f.batch.call_args
    print('COLLISION stale', f.mode, prior.id, fresh.id, 'steps', f.step, f.step + 1, flush=True)


async def _collision(f: Any) -> None:
    before = _attempts(f)
    f.expect_repair = f.loss == 'repair'
    if f.scenario == 'pending':
        await _pending_race(f)
    elif f.scenario == 'resume':
        await _resume_collision(f)
    elif f.scenario.startswith('next-'):
        await _next_delegation(f)
    else:
        assert f.scenario in ('prepared', 'live', 'late')
        await _taken_race(f)
    extra = int(f.scenario.startswith('next-'))
    counts = tuple(n - start for n, start in zip(_attempts(f), before, strict=True))
    puts = 1 + 2 * extra + int(f.scenario in ('resume', 'pending') and f.loss == 'repair'
                               or f.scenario == 'next-pending' and f.loss == 'original')
    assert counts == (puts, puts + 1, 1 + 2 * extra, 1 + 2 * extra, 1 + 2 * extra, 1 + extra), counts
    assert len(f.children) == 1 + extra
    assert not f.errors and f.retired.empty()
    _idle(f)
    print('COLLISION counts', f.mode, 'puts/takes/executor/claim/commit/snapshot', counts, flush=True)


async def _seed_pages(shell: dict, f: Any, history: Any) -> None:
    """Only settlement fixtures run here, before the target or after its loss."""
    from scripts.workflow_run_baseline import _batch, _finish as finish_run, _source
    from runtime.infrastructure.async_work import joined_thread
    history.db, history.conn, history.org = f.db, f.conn, f.org
    history.dispatcher = f.org.workflow_sequential_dispatch
    original = len(f.inputs), len(f.claims), len(f.commits), len(f.entries)
    with f.db._lock, f.conn:
        for table, row in history.rows.items():
            values = ','.join('?' for _ in row)
            f.conn.execute(f'INSERT INTO workflow_seq_{table} VALUES ({values})', row).close()

    def settle(index: int) -> str:
        # Both lexical orders relative to the real target are exercised.
        key = ('Z' if f.scale is not None or f.scenario == 'control' else 'A') + f'-settled-{index:02}'
        _source(history, key)
        _batch(shell, history, f'page-{index:02}')
        finish_run(shell, history)
        sid = f'page-consume-{index:02}'
        shell['s5newsession'](history, sid)
        notice, = shell['s5page'](history, sid, write=True)['notifications']
        assert notice['run_id'] == history.ids.run_id
        shell['s5consume'](history, sid, dict(action='workflow_wait',
            consume_notifications=[notice['notification_id']]), lambda: dict(wait=True))
        f.db.update_task(key, status='completed', block_kind=None, completed_at=datetime.now(timezone.utc).isoformat())
        with f.db.coherent_read_view() as conn:
            assert not conn.execute("SELECT 1 FROM workflow_seq_runs WHERE state!='finished'").fetchone()
            visit, = conn.execute('SELECT task_id FROM workflow_seq_visits WHERE id=?', (history.ids.visit_id,))
        return visit[0]

    for index in range(32 if f.scale is None else f.scale):
        visit = await joined_thread(settle, index)
        # S5 already drove this background visit to terminal state. Retire
        # precisely its real entry notification, without taking the target.
        assert f.queue._queue.qsize() == 1, (index, f.puts[-2:])
        item = f.queue._queue.get_nowait()
        try:
            assert item[:2] == ('scratch', visit)
            f.takes.append(visit)
        finally:
            f.queue._queue.task_done()
        f.background += 1
        if f.scale is not None:
            continue
        key = ('Z' if f.scenario == 'source' else 'A') + f'-held-{index:02}'
        _source(history, key)
        assert f.db._task_pause_store.control(key, held=True, expected_generation=0,
                                              actor='founder', sessions=f.org.sessions)
        # Leave a real nonterminal held root with no dead executor to reap
        # and no runnable job or child for generic startup to publish.
        assert f.db.try_escalate_runtime(key, reason='Private held root at revision cap',
            agent='orchestrator', reason_code='runtime_revise_budget_exhausted')
    assert original == (len(f.inputs), len(f.claims), len(f.commits), len(f.entries))
    if f.scale is None:
        await _drained(f)
        _parked(f)
    else:
        await asyncio.wait_for(f.queue._queue.join(), 5)
        _idle(f)
        assert f.puts == f.takes and not f.queue._pending_counts and f.background == f.scale
        with closing(_reader(f)) as reader:
            assert reader.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone() == (f.scale,)
            assert not reader.execute("SELECT 1 FROM tasks WHERE status!='completed'").fetchone()
        print('SCALE setup drained', f.scale, flush=True)


def _observe_pages(stack: ExitStack, f: Any) -> None:
    from runtime.orchestrator import workflow_continuation, task_pause
    with closing(_reader(f)) as reader:
        sources = [r[0] for r in reader.execute(
            'SELECT source_task_id FROM workflow_seq_source_wait_sets ORDER BY source_task_id')]
        controls = [r[0] for r in reader.execute('SELECT root_task_id FROM task_pause_controls p '
            "JOIN tasks t ON p.root_task_id=t.id WHERE t.status NOT IN ('completed','failed','cancelled','superseded') "
            'OR p.release_pending_generation IS NOT NULL ORDER BY root_task_id')]
        assert reader.execute('SELECT count(*) FROM task_pause_controls WHERE held=1').fetchone()[0] == 32
    if f.variant in PAIRED_BOOT:
        assert len(sources) == len(controls) == 34
        assert sources[32:] == controls[32:] == f.targets
    else:
        assert len(sources) == len(controls) == 33, (sources, controls)
        assert sources.index(f.parent) == (0 if f.scenario == 'control' else 32)
        assert controls.index(f.parent) == (0 if f.scenario == 'source' else 32)
    f.source_pages, f.control_pages = [], []
    f.keys = sources, controls
    source, control = workflow_continuation._source_page, task_pause._pause_discovery_page

    def selected(conn, after, high, budget):
        rows = source(conn, after, high, budget)
        if f.variant not in PAIRED_BOOT or conn is f.conn:
            f.source_pages.append((after, high, [r[0] for r in rows]))
        return rows

    def roots(org, cursor):
        rows = control(org, cursor)
        f.control_pages.append((cursor, [r[0] for r in rows]))
        return rows

    stack.enter_context(patch.object(workflow_continuation, '_source_page', selected))
    stack.enter_context(patch.object(task_pause, '_pause_discovery_page', roots))
    print('RANK', f.mode, sources.index(f.parent)+1, controls.index(f.parent)+1, sources, controls, flush=True)


async def _one_publisher(f: Any) -> None:
    sources, controls = f.keys
    for iteration in range(2):
        if f.scenario == 'source':
            await sweep_sequential(f.org, f.queue, publish=True)
            assert not f.control_pages and f.queue._queue.qsize() == iteration
            await sweep_sequential(f.org, f.queue, publish=True)
            assert f.source_pages[-2:] == [('', None, sources), (sources[31], None, sources[32:])]
        else:
            await discover_pause_work(f.org, f.queue)
            assert not f.source_pages and f.queue._queue.qsize() == iteration
            await discover_pause_work(f.org, f.queue)
            await discover_pause_work(f.org, f.queue)
            assert f.control_pages[-3:] == [('', controls[:32]), (controls[31], controls[32:]), (controls[32], [])]
        assert f.queue._queue.qsize() == 1 and f.puts[-1] == f.parent
        print('PAGE', f.mode, iteration, f.source_pages, f.control_pages, flush=True)
    assert f.puts[len(f.takes):] == [f.parent] and not f.queue._admission_reservations


def _attempts(f: Any) -> tuple[int, ...]:
    return tuple(map(len, (f.puts, f.takes, f.inputs, f.claims, f.commits, f.snapshots)))


def _observe_names(stack: ExitStack, phase: str, path: Path) -> list:
    """Observe naming before any deferred validation or recovery can finish."""
    from runtime.identities import registry
    from runtime.workflows.authority import WorkflowAuthorityCoordinator

    def image():
        with closing(_reader(SimpleNamespace(db_path=path))) as c:
            c.execute('BEGIN').close()
            tables = ('identity_name_schema', 'identity_name_owners', 'identity_name_claims')
            if not c.execute("SELECT 1 FROM sqlite_schema WHERE name GLOB 'identity_name_*'").fetchone():
                return None
            return tuple(c.execute('SELECT rowid,* FROM ' + table + ' ORDER BY rowid').fetchall()
                         for table in tables)

    before = image()
    assert (before is None) == (phase == 'lose')
    events, reserved = [], []
    interval = WorkflowAuthorityCoordinator.writer_interval
    refresh, load = registry.refresh_names, registry.load_names

    def ready(org):
        assert org.naming_readiness == 'ready' and org.naming_diagnostic is None
        current = image()
        marker, owners, claims = current
        assert [row[1:] for row in marker] == [(1, 2, 'scratch')]
        agents = (MANAGER, WORKER, 's3_alt', 's3_review')
        assert sorted(row[1:] for row in owners) == sorted([
            ('founder', 'founder', 'founder', 'founder', 1),
            *(('agent', key, 'active', key, 1) for key in agents)])
        assert sorted(row[1:] for row in claims) == sorted([
            ('founder', 'founder', 'founder', 1, 0), *((key, 'agent', key, 1, 0) for key in agents)])
        if before is not None:
            assert current == before
        with closing(_reader(SimpleNamespace(db_path=path))) as c:
            assert c.execute('SELECT version FROM ordinary_stage_ready').fetchall() == [(1,)]

    @contextmanager
    def writer(owner, **kwargs):
        with interval(owner, **kwargs) as lease:
            if kwargs['publisher'] != 'identity_names_load':
                yield lease
                return
            assert not reserved
            reserved.append(lease.native_disposition)
            yield lease
            lease_owner = reserved.pop()
            assert not lease_owner.uncertain
            events.append('reserved')

    def refreshing(org, *, install=False, writer=None):
        assert writer is not None and reserved == [writer] and install == (phase == 'lose')
        assert image() == before and not org._startup_publication_held
        result = refresh(org, install=install, writer=writer)
        assert result, org.naming_diagnostic
        ready(org)
        events.append('install' if install else 'refresh')
        return result

    def loading(org):
        assert phase != 'boot'
        result = load(org)
        assert result, org.naming_diagnostic
        ready(org)
        events.append('load')
        return result

    stack.enter_context(patch.object(WorkflowAuthorityCoordinator, 'writer_interval', writer))
    stack.enter_context(patch.object(registry, 'refresh_names', refreshing))
    stack.enter_context(patch.object(registry, 'load_names', loading))
    return events


def _observe_deferred_store(stack: ExitStack) -> list:
    """Distinguish a missing namespace from a structurally incomplete lookup."""
    from runtime.identities import registry
    from runtime.infrastructure.db.audit import AuditMixin
    from runtime.orchestrator.producer_move import ProducerMoveAdmission

    events = []
    install, write, refresh = AuditMixin.install_stage_lookup, ProducerMoveAdmission.write_writer, registry.refresh_names

    def checked(db):
        assert db._coding_startup_validation.reason
        try:
            install(db)
        except sqlite3.IntegrityError as exc:
            assert str(exc) == 'ordinary_stage_lookup_invalid' and not db.in_transaction
            events.append('refused')
            raise
        events.append('installed')

    def recorded(admission, state):
        write(admission, state)
        if state.publisher == 'identity_names_load':
            events.append((state.state, state.writer_id))

    def reserved(org, *, install=False, writer=None):
        assert not install and not org._startup_publication_held and writer.writer_id
        assert events == ['installed', ('active', writer.writer_id)]
        assert not refresh(org, install=install, writer=writer)
        assert writer.uncertain and org.naming_readiness == 'unavailable'
        assert org.naming_diagnostic == 'naming_not_installed'
        events.append('absent')

    stack.enter_context(patch.object(AuditMixin, 'install_stage_lookup', checked))
    stack.enter_context(patch.object(ProducerMoveAdmission, 'write_writer', recorded))
    stack.enter_context(patch.object(registry, 'refresh_names', reserved))
    return events


def _interrupt_load(stack: ExitStack) -> list[int]:
    """Expire only the live schema selector, from inside SQLite's progress hook."""
    from runtime.daemon import org_state
    from runtime.daemon.coding_startup_validation import deadline_interrupt
    from runtime.workflows.sequential_history import _sql_budgets
    read = org_state.read_workflow_schema_for_org_load
    progress = _ReadBudget.progress
    interrupted = []

    def load(conn, **kwargs):
        if interrupted or not kwargs.get('schema_only') or kwargs.get('expected_org_slug') != 'scratch':
            return read(conn, **kwargs)
        target = []

        def expire(meter):
            active = _sql_budgets.get()
            if not target and active and active[-1][0] is conn and active[-1][1] is meter:
                target.append(meter)
                meter.deadline = time.monotonic()
            return progress(meter)

        with patch.object(_ReadBudget, 'progress', expire):
            try:
                return read(conn, **kwargs)
            except sqlite3.OperationalError as exc:
                assert deadline_interrupt(exc) and not conn.in_transaction
                assert len(target) == 1 and exc.__cause__.allowance is target[0]
                interrupted.append(target[0].sql_steps)
                print('INTERRUPT original selector', exc.sqlite_errorcode, interrupted, flush=True)
                raise

    stack.enter_context(patch.object(org_state, 'read_workflow_schema_for_org_load', load))
    return interrupted


@asynccontextmanager
async def _join_startup(f: Any, state: Any, lock: Any):
    """Join the real startup cleanup thread, including on an idle reopen."""
    from runtime.daemon import jobs_runner
    from runtime.infrastructure.async_work import joined_thread
    select = f.db.get_consumed_task_completion_recovery_owners
    settle = f.db.settle_consumed_task_completion_recovery_jobs
    kill = run_step._kill_jobs_for_terminating_task
    terminate = jobs_runner.terminate_jobs_for_task
    handoff = run_step._handoff_recovery_parent
    started, stages = [], []
    delayed = f.scenario == 'recovered-child' and f.phase == 'boot'
    order = f.validation_order
    collision = f.phase == 'boot' and f.loss in JOIN_BOOT
    ready_first = collision or order in ('ready-first', 'race')
    if order == 'race':
        f.join_race = threading.Barrier(2, timeout=20)
    drain_error = RuntimeError('private drain failure')
    failures = []
    drained_before_validation = threading.Event()
    release = threading.Event()
    child, = f.children
    if f.variant.startswith('ordinary-'):
        assert f.phase == 'reopen' or f.phase == 'boot' and f.variant in (*BOOT_CALLBACKS, *PAIRED_BOOT)
        with closing(_reader(f)) as peer:
            assert not peer.execute('SELECT 1 FROM task_completion_recoveries').fetchall()
        with patch.object(f.db, 'get_consumed_task_completion_recovery_owners', wraps=select) as scan, \
                patch.object(run_step, '_handoff_recovery_parent', wraps=handoff) as wake:
            await joined_thread(_initialize_runnable_startup, state, lock_proof=lock.proof)
            scan.assert_called_once_with()
            wake.assert_not_called()
        yield
        return
    with closing(_reader(f)) as peer:
        sid, result_id = peer.execute("SELECT recovery_session_id,accepted_result_id FROM task_completion_recoveries "
                                      "WHERE task_id=? AND state='callback_consumed'", (child,)).fetchone()
    owner = (WORKER, sid, result_id, 'completed')
    owned = ()
    if order == 'jobs':
        from runtime.models import JobRecord
        owned = ('JOB-901', 'JOB-903')
        for job in (*owned, 'JOB-902'):
            f.db.insert_job(JobRecord(id=job, task_id=child, agent_name=WORKER, interpreter='bash',
                created_at=datetime.now(timezone.utc).isoformat(), title='private', rationale='settlement',
                script_text='true', status='running' if job in owned else 'completed'))

    def selected():
        rows = select()
        row, = [item for item in rows if item['task_id'] == child]
        assert row['parent_task_id'] == f.parent
        assert tuple(row[key] for key in ('agent', 'recovery_session_id', 'accepted_result_id', 'status')) == owner
        stages.append('select')
        return rows

    def settled(**kwargs):
        assert kwargs['task_id'] == child
        assert tuple(kwargs[key] for key in ('agent', 'recovery_session_id', 'result_row_id', 'terminal_status')) == owner
        if order == 'lost-settlement':
            assert settle(**(kwargs | dict(result_row_id=-1))) is None
            stages.append('lost')
            return None
        jobs = settle(**kwargs)
        assert jobs == owned
        if owned:
            with closing(_reader(f)) as peer:
                assert peer.execute('SELECT id,status,reason FROM jobs ORDER BY id').fetchall() == [
                    ('JOB-901', 'failed', 'task_ended'), ('JOB-902', 'completed', None),
                    ('JOB-903', 'failed', 'task_ended')]
        stages.append('settle')
        return jobs

    def cleanup(orch, task_id, **kwargs):
        if task_id != child:
            return kill(orch, task_id, **kwargs)
        assert kwargs['recovery_owner'] == owner and kwargs['recovery_job_ids'] == owned
        assert isinstance(kwargs['after_recovery_cleanup'], run_step._RecoveredChildWake)
        current = threading.get_ident()
        start = threading.Thread.start

        def capture(thread):
            start(thread)
            if threading.get_ident() == current:
                started.append(thread)

        with patch.object(threading.Thread, 'start', capture):
            return kill(orch, task_id, **kwargs)

    async def drained(task_id, **kwargs):
        assert not f.db._lock._is_owned()
        result = await terminate(task_id, **kwargs)
        if task_id == child:
            assert not result and kwargs['inflight_to_task'] == {key: child for key in owned}
            stages.append('drain')
            if order == 'failed-drain':
                raise drain_error
        return result

    def delivered(db, **kwargs):
        assert not db._lock._is_owned()
        if ready_first:
            assert stages == ['select', 'settle', 'drain']
            if order == 'ready-first' or collision:
                drained_before_validation.set()
                assert release.wait(30)
                assert db._coding_startup_validation.reason is None
        if delayed:
            assert release.wait(30)
            assert f.puts == f.takes == [f.parent] and not f.inputs
            assert len(f.deliveries) == 1 and f.deliveries[0].repair
        elif collision:
            assert f.puts == [f.parent] and not f.inputs and not f.claims
            assert f.takes == ([] if f.loss == 'join-pending' else [f.parent])
        else:
            assert not f.puts
        if f.phase == 'reopen' and f.loss == 'join-original':
            bridge = f.org.orchestrator._workflow_continuation
            delivery = bridge.ordinary_delivery
            vetoes = []

            def observe(key, **options):
                try:
                    return delivery(key, **options)
                except ValueError as exc:
                    vetoes.append((key, options['child_id'], getattr(exc, 'code', None)))
                    raise

            with patch.object(bridge, 'ordinary_delivery', observe):
                answer = handoff(db, **kwargs)
            if f.variant == 'manager-escalate':
                # Startup closes the already failed manager's attempt. Its
                # refusal receipt shares the action with the earlier POST.
                with closing(_reader(f)) as peer:
                    peer.execute('BEGIN')
                    (key, attempt, result, sid), = peer.execute(
                        "SELECT t.id,a.attempt_id,a.result_id,a.manager_session_id FROM tasks t "
                        "JOIN authority_policy_v2_attempts a ON a.root_task_id=t.id "
                        "AND a.manager_session_id=t.current_session_id AND a.manager_agent=t.assigned_agent "
                        "WHERE t.parent_task_id=? AND t.status='failed' AND a.finalization_state='owner_lost' "
                        "AND a.refusal_code='cancelled' AND a.stage='admitted'", (f.parent,))
                    (debit,), = peer.execute("SELECT id FROM audit_log WHERE task_id=? AND "
                        "action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'", (f.parent,))
                    (posted, raw), = peer.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND agent=? "
                        "AND action='completion_report' AND json_extract(payload,'$._result_row_id')=?",
                        (key, MANAGER, result))
                    assert posted < debit and json.loads(raw)['_result_session_id'] == sid
                    stage, receipt = peer.execute("SELECT id,action,agent,payload FROM audit_log WHERE task_id=? "
                        "AND id>? AND action IN ('authority_policy_v2_result_stage','completion_report') ORDER BY id",
                        (key, debit))
                    assert stage[1:3] == ('authority_policy_v2_result_stage', MANAGER)
                    event = json.loads(stage[3])
                    assert (event['stage'], event['finalization_state'], event['attempt_id'], event['result_id'],
                            event['refusal_code']) == ('refused', 'owner_lost', attempt, result, 'cancelled')
                    assert receipt[1:3] == ('completion_report', MANAGER)
                    assert json.loads(receipt[3]) == dict(attempt_id=attempt, result_id=result, refusal_code='cancelled')
                    print('ORIGINAL escalation closed', f.mode, posted, debit, stage[0], receipt[0], flush=True)
            assert vetoes == [(f.parent, child, 'ordinary_original_only')], (vetoes, f.puts)
            assert not f.puts and not f.queue._pending_counts
            print('ORIGINAL charged failure refused at startup', f.mode, vetoes, flush=True)
        else:
            answer = handoff(db, **kwargs)
        if f.loss == 'join-unknown' and f.phase == 'reopen':
            assert not answer and not f.puts and not f.queue._pending_counts
            print('JOIN original refused with unresolved preparation', f.mode, child, flush=True)
        if collision:
            assert answer
        stages.append('handoff')
        return answer

    registration = ExitStack()
    if order == 'race':
        validation = f.db._coding_startup_validation
        register = validation.after_cleanup

        def competing(*args):
            assert not f.db._lock._is_owned()
            drained_before_validation.set()
            f.join_race.wait()
            return register(*args)

        registration = patch.object(validation, 'after_cleanup', competing)

    def observe_error(args):
        failures.append((args.thread, args.exc_value))

    errors = patch.object(threading, 'excepthook', observe_error) if order == 'failed-drain' else ExitStack()
    with errors, registration, patch.object(f.db, 'get_consumed_task_completion_recovery_owners', selected), \
            patch.object(f.db, 'settle_consumed_task_completion_recovery_jobs', settled), \
            patch.object(run_step, '_kill_jobs_for_terminating_task', cleanup), \
            patch.object(jobs_runner, 'terminate_jobs_for_task', drained), \
            patch.object(run_step, '_handoff_recovery_parent', delivered):
        try:
            await joined_thread(_initialize_runnable_startup, state, lock_proof=lock.proof)
            if ready_first:
                assert await joined_thread(drained_before_validation.wait, 10)
            yield
        finally:
            release.set()
            for thread in started:
                await joined_thread(thread.join, 30)
                assert not thread.is_alive()
    if order == 'lost-settlement':
        assert not started and stages == ['select', 'lost']
    elif order == 'failed-drain':
        assert len(started) == 1 and stages == ['select', 'settle', 'drain']
        assert failures == [(started[0], drain_error)]
    else:
        assert len(started) == 1 and stages == ['select', 'settle', 'drain', 'handoff'], stages
    if collision and f.scenario == 'recovered-then':
        assert f.stale_members == [child] and f.recovery_locks == ['select', 'refused']
        assert f.child_wake.call_count == 1 and f.join_reads and not f.join_effects
        assert not f.advance_results and not f.clears and not f.inputs
        assert f.puts == [f.parent]
        pending = [('scratch', f.parent, None)] if f.loss == 'join-pending' else []
        assert list(f.queue._queue._queue) == pending
        print('JOIN earlier leg refused after clear on boot', f.mode, child, flush=True)
    elif collision:
        added = [] if f.loss == 'join-pending' else [f.parent]
        assert f.puts == [f.parent, *added] and f.join_effects == added and not f.inputs
        assert f.join_reads and f.child_wake.call_count == 1 and f.recovery_locks == ['select', 'put']
        assert list(f.queue._queue._queue) == [('scratch', f.parent, None)]
        if f.scenario == 'recovered-final':
            assert not f.advance_results and not f.clears
    elif delayed:
        assert not f.inputs and f.puts == [f.parent, f.parent]
        original = _queued_return(f)
        assert not original.repair and original.pending_key == f.deliveries[0].pending_key
    elif f.validation_order and not ready_first:
        from runtime.daemon.coding_startup_validation import PENDING
        assert f.db._coding_startup_validation.reason == PENDING
        assert not f.join_reads and not f.join_effects and not f.child_wake.called
        assert f.recovery_start == _attempts(f) and f.baseline == _watermark(f)
    else:
        assert not f.inputs and len(f.puts) == int(f.phase == 'boot')
    print('JOIN startup exact consumed owner, jobs', owned, child, owner, stages, f.puts, flush=True)


async def _boot_services(f: Any, state: Any, validation: Any) -> None:
    org, loop = f.org, asyncio.get_running_loop()
    await discover_completed_workflow_handoffs(state)
    await _wire_then_start_workers(state, loop)
    assert state.queue._publication_loop is loop
    if validation is not None:
        await asyncio.wait_for(asyncio.shield(validation.task), 65)
    assert org.orchestrator._sessions is org.sessions and org.orchestrator._queue is f.queue
    assert org.orchestrator._host_supervisor is state.host_supervisor
    assert not org.db.recover_orphaned_running_jobs(now_iso=datetime.now(timezone.utc).isoformat())
    attach_jobs_resume_main_loop(loop, lambda slug: state.orgs[slug].orchestrator)
    assert not org.db.list_tasks_blocked_on_jobs()
    await discover_pause_work(org, f.queue)


async def _dynamic_withdrawal(shell: dict, runtime: Any, home: Path, missing: bool) -> None:
    """A dynamic add has an independent native ticket and an attachment token."""
    from runtime.daemon.queue import _publication_owner, _AttachmentNotificationQueue
    from runtime.workflows.profile_coordinator import ProfileCoordinator

    parent, step, previous, child, inode, baseline = json.loads((home / 'return.json').read_text())
    key = 'scratch', parent
    path = shell['OrgPaths'](runtime.orgs_dir / 'scratch').db_path
    assert inode == path.stat().st_ino and step == 3
    state = DaemonState(runtime=runtime, settings=shell['Settings']())
    state.profile_coordinator = ProfileCoordinator(daemon_home=home, orgs=state.orgs,
        capture_orgs=state._capture_profile_orgs, hold_startup=state._hold_startup_orgs,
        org_roots=runtime.iter_org_roots)
    loop = asyncio.get_running_loop()
    submit = loop.call_soon_threadsafe
    queued, release = asyncio.Event(), threading.Event()
    delayed, deliveries = [], []
    put = _AttachmentNotificationQueue.enqueue

    def tagged(adapter, slug, task_id, *, metadata=None):
        assert key == (slug, task_id) and _publication_owner.get() is adapter
        delivery = metadata['ordinary_return']
        assert delivery.repair and delivery.identity[11][0] == child
        deliveries.append(delivery)
        return put(adapter, slug, task_id, metadata=metadata)

    def post(callback, *args, **kwargs):
        adapter = _publication_owner.get()
        if adapter is None or getattr(callback, '__qualname__', '') != '_Publication.send.<locals>.deliver':
            return submit(callback, *args, **kwargs)
        assert not delayed and not args and not kwargs and adapter.has_unretired_puts()
        assert not state.queue._admission_lock._is_owned()
        delayed.append((adapter, callback))
        submit(queued.set)
        assert release.wait(10)
        raise OSError('private dynamic submission')

    def busy():
        assert org._native_task_users == {token} and not org._runner_tasks
        assert not state.queue._native_work and state.get_org('scratch') is org
        assert state.queue._admission_reservations == {key}
        with patch.object(org.db, 'close', wraps=org.db.close) as closing_db:
            for operation, reason in ((org.close, 'native_tasks_in_flight'),
                    (lambda: state._assert_can_remove_org('scratch'), 'native_tasks_in_flight'),
                    (state._assert_attachment_loads_idle, 'attachment_native_in_flight_or_unsafe')):
                try:
                    operation()
                except RuntimeError as exc:
                    assert exc.args == (reason,), exc
                else:
                    raise AssertionError('attachment lost custody')
            closing_db.assert_not_called()
        assert org.db.get_task(parent).current_session_id == previous

    try:
        with patch.object(loop, 'call_soon_threadsafe', post), patch.object(_AttachmentNotificationQueue, 'enqueue', tagged):
            request = asyncio.create_task(state.add_org('scratch'))
            try:
                await asyncio.wait_for(queued.wait(), 25)
                (adapter, callback), = delayed
                owner, = state._attachment_owners.values()
                inner, = state._attachment_tasks
                work, = state._attachment_workers.values()
                token, org = owner['native_token'], owner['org']
                assert work['owner'] is owner and owner['task'] is inner and token is not None
                assert owner['published'] and owner['notifications'] is adapter
                assert not work['returned'].is_set() and not work['worker'].done() and len(deliveries) == 1
                busy()
                request.cancel()
                await asyncio.sleep(0)
                assert not request.done() and not inner.done()
                release.set()
                async with asyncio.timeout(4):
                    while state._attachment_workers:
                        await asyncio.sleep(0)
                assert work['returned'].is_set() and work['worker'].result() is None
                assert work['result'] is None and adapter.returned.is_set() and adapter.has_unretired_puts()
                for _ in range(2):
                    request.cancel()
                    inner.cancel()
                    await asyncio.sleep(0)
                    assert not inner.done() and not request.done()
                    busy()
                if missing:
                    result, = await asyncio.wait_for(asyncio.gather(request, return_exceptions=True), 8)
                    assert isinstance(result, TimeoutError) and result.args == ('publication_return_unknown',)
                    assert inner.done() and adapter.has_unretired_puts()
                    busy()
                callback()
            finally:
                release.set()
                await asyncio.gather(request, return_exceptions=True)
            assert not state.queue._pending_counts and state.queue._queue.empty()
            assert _watermark(SimpleNamespace(db_path=path, parent=parent)) == baseline
            if missing:
                assert owner['native_token'] is token and list(state._attachment_owners.values()) == [owner]
                busy()
            else:
                assert inner.cancelled() and request.cancelled()
                assert owner['native_token'] is None and not adapter.has_unretired_puts()
                assert not org._native_task_users and not state.queue._admission_reservations
                state._assert_attachment_loads_idle()
        print('PAID dynamic tagged withdrawal', parent, child, 'retained', missing, flush=True)
    finally:
        try:
            await state.close_all()
        except RuntimeError as exc:
            assert missing and exc.args == ('attachment_native_in_flight_or_unsafe',), exc
            assert not org._local_close_complete
        else:
            assert not missing and org._local_close_complete
        finally:
            state.metrics_store.close()


def _pair_checkpoint(f: Any, checkpoint: Path, pair_file: Path) -> None:
    assert f.targets == sorted(set(f.targets)) and len(f.targets) == 2
    images = [_watermark(SimpleNamespace(db_path=f.db_path, parent=key)) for key in f.targets]
    before = f.phase == 'intact'
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        assert not peer.execute('SELECT 1 FROM task_completion_recoveries').fetchall()
        for (key, step, previous, child), image in zip(f.pair, images, strict=True):
            assert step == 3 and f.db.get_task(child).status == 'completed'
            task = f.db.get_task(key)
            assert task.orchestration_step_count == (3 if before else 4)
            assert (task.current_session_id == previous) == before
            assert (task.status, task.block_kind) == (('in_progress', 'delegated') if before else ('completed', None))
            assert peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                'WHERE root_task_id=?', (key,)).fetchone() == (0, 0, None)
            assert [item['phase'] for item in image['journal']] == ([] if before else ['unknown'])
    checkpoint.write_text(json.dumps((*f.pair[0], f.db_path.stat().st_ino, images[0])))
    pair_file.write_text(json.dumps((f.pair, [image['journal'] for image in images])))
    print('PAIR checkpoint', f.mode, f.targets, flush=True)


async def _paired_boot(f: Any, owner: Any, interrupted: list[int]) -> None:
    """Hold the first ready pass at its first reservation, past page one."""
    from runtime.daemon.coding_startup_validation import PENDING
    from runtime.daemon.queue import _AttachmentNotificationQueue
    from runtime.workflows import sequential_settlement

    assert len(interrupted) == 1 and interrupted[0] > 0 and owner.reason == PENDING
    loop, main = asyncio.get_running_loop(), threading.get_ident()
    org, queue = f.org, f.queue
    bridge = org.orchestrator._workflow_continuation
    turn = org._boot_rediscovery
    late = f.variant.endswith('-late')
    validation_first = f.variant.endswith('-validation')
    winner = 'validation' if validation_first or late else 'wiring'
    settled = asyncio.Event()
    ready, blocked, reserved = asyncio.Event(), asyncio.Event(), asyncio.Event()
    proceed, validate_now = threading.Event(), threading.Event()
    calls, attempts, checks, proofs, releases, completed, adapters = [], [], [], [], [], [], []
    peers = []
    acquire = turn.acquire
    validate, finish, joins = owner.validate, owner.finish, owner._release_joins
    settle = sequential_settlement.settle_closed_visits
    discover = org.orchestrator._rediscover_returned
    reserve, release = queue._reserve_bounded_enqueue, queue._release_bounded_enqueue
    available, prove = queue.join_available, bridge._paid_proof

    def validation():
        assert validate_now.wait(35)
        validate()
        completed.append('validate')

    def finished(current):
        finish(current)
        completed.append('finish')

    def released(state):
        assert owner.reason is None and state is f.state
        joins(state)
        completed.append('joins')

    async def settling(current, target):
        await settle(current, target)
        if current is f.state.orgs['peer']:
            peers.append(current.slug)
            settled.set()
            if not late:
                await asyncio.wait_for((reserved if validation_first else ready).wait(), 40)

    async def entering():
        task = asyncio.current_task()
        assert task in org._runner_tasks and queue._publication_loop is loop
        role = 'validation' if task is owner.task else 'wiring'
        if role == 'validation':
            assert completed == ['validate', 'finish', 'joins'] and owner.reason is None
            ready.set()
            if not late and not validation_first:
                await asyncio.wait_for(reserved.wait(), 20)
        if not late and role != winner:
            assert turn.locked() and reserved.is_set()
            assert attempts == [(f.targets[0], True)] and len(calls) == 1
            blocked.set()
        result = await acquire()
        assert result and turn.locked()
        if adapters:
            assert adapters[-1].returned.is_set() and not adapters[-1].has_unretired_puts()
        calls.append((role, owner.reason, queue.is_running(), task))
        return result

    def published(*, queue):
        assert isinstance(queue, _AttachmentNotificationQueue) and queue.join_queue() is f.queue
        assert len(calls) == len(adapters) + 1 and calls[-1][-1] in org._runner_tasks
        assert threading.get_ident() != main and turn.locked()
        adapters.append(queue)
        return discover(queue=queue)

    def reserving(slug, key, **kwargs):
        won = reserve(slug, key, **kwargs)
        if slug == 'scratch' and key in f.targets:
            attempts.append((key, won))
            if won and key == f.targets[0]:
                assert not org.db._lock._is_owned() and not queue._admission_lock._is_owned()
                assert calls[-1][:3] == (winner, None, late)
                loop.call_soon_threadsafe(reserved.set)
                assert proceed.wait(15)
        return won

    def releasing(key):
        release(key)
        if key[0] == 'scratch' and key[1] in f.targets:
            releases.append(key[1])

    gates = (org.workflow_authority._async_writer_lock, org.teams_lock, org.db_lock)

    def granted(current, key, budget, **kwargs):
        answer = available(current, key, budget, **kwargs)
        if current is org and key in f.targets:
            assert threading.get_ident() == main and kwargs['reserved']
            assert all(gate.locked() for gate in gates) and turn.locked()
            checks.append((key, answer))
        return answer

    def proven(key, expected):
        proof, route = prove(key, expected)
        assert threading.get_ident() != main and turn.locked() and all(gate.locked() for gate in gates)
        assert proof and proof.payments
        proofs.append(key)
        return proof, route

    with patch.object(turn, 'acquire', entering), patch.object(owner, 'validate', validation), \
            patch.object(owner, 'finish', finished), patch.object(owner, '_release_joins', released), \
            patch.object(sequential_settlement, 'settle_closed_visits', settling), \
            patch.object(org.orchestrator, '_rediscover_returned', published), \
            patch.object(queue, '_reserve_bounded_enqueue', reserving), \
            patch.object(queue, '_release_bounded_enqueue', releasing), \
            patch.object(queue, 'join_available', granted), patch.object(bridge, '_paid_proof', proven):
        owner.start(f.state, org)
        wiring = asyncio.create_task(_boot_services(f, f.state, None))
        try:
            await asyncio.wait_for(settled.wait(), 20)
            if late:
                await asyncio.wait_for(asyncio.shield(wiring), 30)
                assert queue.is_running() and queue._publication_loop is loop
                assert owner.reason == PENDING and not f.puts and not f.source_pages and not attempts
            validate_now.set()
            await asyncio.wait_for((reserved if late else blocked).wait(), 45)
            if not late:
                assert not queue.is_running() and owner.task in org._runner_tasks and wiring in org._runner_tasks
                assert len(turn._waiters) == 1 and not turn._waiters[0].done()
                assert len(adapters) == 1 and not adapters[0].returned.is_set()
            assert not checks and not proofs and not f.puts and not f.takes
            assert queue._admission_reservations == {('scratch', f.targets[0])}
        finally:
            validate_now.set()
            proceed.set()
            await asyncio.gather(wiring, owner.task)
    print('PAIR boot', f.mode, [row[:3] for row in calls], attempts, checks, proofs, releases,
          f.source_pages, f.control_pages, f.puts, flush=True)
    assert peers == ['peer'] and completed == ['validate', 'finish', 'joins']
    assert queue.is_running() and not turn.locked() and queue._publication_loop is loop
    assert not f.child_wake.called and not f.join_reads and not f.join_effects
    assert not f.inputs and not f.takes and not f.claims and not f.commits and not f.errors
    assert len(adapters) == 2 and adapters[0] is not adapters[1]
    assert all(a.returned.is_set() and not a.has_unretired_puts() for a in adapters)
    assert [row[0] for row in calls] == (['validation', 'wiring'] if validation_first else ['wiring', 'validation'])
    assert [row[1] for row in calls] == ([PENDING, None] if late else [None, None])
    sources, controls = f.keys
    traversals = 1 if late else 2
    assert f.source_pages == [('', sources[-1], sources[:33]),
                              (sources[31], sources[-1], f.targets)] * traversals
    assert f.control_pages == [('', controls[:32])]
    assert [call.args[0] for call in f.wake.call_args_list if call.kwargs.get('recover')] == sources * traversals
    assert attempts == [(key, won) for won in (True, False)[:traversals] for key in f.targets]
    assert checks == [(key, True) for key in f.targets for _ in range(2)]
    assert proofs == releases == f.puts == f.targets
    assert list(queue._queue._queue) == [('scratch', key, None) for key in f.targets]
    assert f.baseline == _watermark(f)
    _idle(f)


async def _boot_withdrawal(f: Any, validation: Any, interrupted: list[int]) -> None:
    from runtime.daemon.coding_startup_validation import PENDING

    loop = asyncio.get_running_loop()
    wiring = 'wiring' in f.variant
    stage = 'start' if f.variant.endswith('-start') else 'deliver'
    await discover_completed_workflow_handoffs(f.state)
    assert not f.queue.is_running() and not f.puts and not f.takes
    if wiring:
        assert not interrupted and validation is None

        def operation():
            return _wire_then_start_workers(f.state, loop)
    else:
        assert len(interrupted) == 1 and validation.reason == PENDING
        assert f.queue._publication_loop is None
        await _wire_then_start_workers(f.state, loop)
        assert f.queue._publication_loop is loop and f.queue.is_running() and not f.puts

        def operation():
            validation.start(f.state, f.org)
            return validation.task

    initial = tuple(f.queue._worker_tasks)
    await _withdraw_paid(f, operation, stage, False)
    assert tuple(f.queue._worker_tasks) == initial and f.queue.is_running() != wiring
    assert f.queue._publication_loop is loop and not f.org._boot_rediscovery.locked()
    if not wiring:
        assert validation.reason is None and validation._joins is None
    assert not f.puts and not f.inputs and not f.takes and not f.claims and not f.commits and not f.errors
    assert f.recovery_start == _attempts(f) and f.baseline == _watermark(f)
    print('VALIDATION isolated boot owner', f.mode, 'workers', len(initial), flush=True)


async def _validation_boot(f: Any, state: Any, owner: Any, interrupted: list[int]) -> None:
    from runtime.daemon.coding_startup_validation import EXHAUSTED, PENDING, deadline_interrupt
    from runtime.daemon.queue import _AttachmentNotificationQueue
    order = f.validation_order or f.scenario
    assert len(interrupted) == 1 and interrupted[0] > 0 and owner.reason == PENDING
    stat = f.db_path.stat()
    assert owner.identity == (stat.st_dev, stat.st_ino) and owner.path == f.db_path.resolve()
    loop = asyncio.get_running_loop()
    entered, release = asyncio.Event(), threading.Event()
    validate, finish = owner.validate, owner.finish
    publish = f.org.orchestrator._rediscover_returned
    passes, completed, errors = [], [], []

    def gated():
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(30):
            errors.append('validation gate timeout')
            raise TimeoutError('validation gate timeout')
        try:
            if order == 'exhaust':
                progress = _ReadBudget.progress

                def expire(meter):
                    meter.deadline = time.monotonic()
                    return progress(meter)

                with patch.object(_ReadBudget, 'progress', expire):
                    validate()
            else:
                validate()
        except Exception as exc:
            errors.append('deadline_interrupt' if deadline_interrupt(exc) else getattr(exc, 'code', type(exc).__name__))
            raise
        completed.append('validated')

    def finished(org):
        finish(org)
        completed.append('finished')
        if order in ('receipt', 'join'):
            # A competing durable image arrives after drain, before release.
            with closing(sqlite3.connect(f.db_path, timeout=0)) as peer, peer:
                assert peer.execute('PRAGMA journal_mode').fetchone() == ('wal',)
                if order == 'receipt':
                    sql = "UPDATE task_completion_recoveries SET provider_session_id='other' WHERE task_id=?"
                    key = f.children[0]
                else:
                    field = 'active_chain' if f.scenario in RECOVERED_THEN else 'active_fanout'
                    sql = f"UPDATE tasks SET {field}=' '||{field} WHERE id=? AND {field} IS NOT NULL"
                    key = f.parent
                assert peer.execute(sql, (key,)).rowcount == 1
                f.replacement = peer.execute('SELECT active_chain,active_fanout,provider_session_id FROM tasks t '
                    'JOIN task_completion_recoveries r ON t.id=? WHERE r.task_id=?',
                    (f.parent, f.children[0])).fetchall()

    take_joins = owner._release_joins

    def release_joins(current):
        assert not f.db._lock._is_owned()
        if order == 'race':
            f.join_race.wait()
        if order == 'attachment':
            with patch.object(state, 'orgs', {org_slug: object() for org_slug in state.orgs}):
                take_joins(current)
        else:
            take_joins(current)
        assert owner._joins is None

    # Cleanup can win the tie and publish while a discovery worker is
    # reading. Attribute that put inside the synchronous receipt callback,
    # never by which worker happened to be running at the same time.
    original_slots = []

    def trace_receipt(lock, effect):
        def deliver():
            assert asyncio.get_running_loop() is loop and lock is f.db._lock and lock._is_owned()
            before = len(f.puts)
            result = effect()
            original_slots.extend(range(before, len(f.puts)))
            return result

        return recovery(lock, deliver)

    def observed(*, queue):
        assert isinstance(queue, _AttachmentNotificationQueue)
        assert queue.join_queue() is f.queue and f.queue._publication_loop is loop
        assert f.org._boot_rediscovery.locked()
        before = len(f.puts)
        publish(queue=queue)
        passes.append((owner.reason, f.queue.is_running(), list(range(before, len(f.puts))), queue))

    with patch.object(owner, 'validate', gated), patch.object(owner, 'finish', finished), \
            patch.object(owner, '_release_joins', release_joins), \
            patch.object(f.org.orchestrator, '_rediscover_returned', observed), ExitStack() as trace:
        if order == 'race':
            recovery = f.queue.publish_recovery
            trace.enter_context(patch.object(f.queue, 'publish_recovery', trace_receipt))
        owner.start(state, f.org)
        try:
            await asyncio.wait_for(entered.wait(), 10)
            if order != 'early':
                await _boot_services(f, state, None)
                assert f.queue.is_running() and owner.reason == PENDING
                assert f.recovery_start == _attempts(f) and f.baseline == _watermark(f)
                assert [(reason, puts) for reason, _, puts, _ in passes] == [(PENDING, [])]
                if order == 'invalid':
                    # History is immutable. Append contradictory source evidence
                    # on the private DB after structure admission, before validate.
                    with f.db._lock, f.conn:
                        with closing(f.conn.execute(
                                "INSERT INTO workflow_seq_evidence(id,run_id,kind,evidence_bytes,evidence_digest,"
                                "task_id,principal,session_id,result_id) SELECT id||'-conflict',run_id,kind,"
                                "evidence_bytes,?,task_id,principal,session_id,result_id FROM workflow_seq_evidence "
                                "WHERE kind='outer' AND visit_id IS NULL", ('0' * 64,))) as cursor:
                            assert cursor.rowcount == 1
        finally:
            release.set()
            await asyncio.wait_for(asyncio.shield(owner.task), 65)
        if order == 'early':
            assert owner.reason is None and not f.queue.is_running()
            if not f.validation_order:
                assert f.puts == [f.parent]
            await _boot_services(f, state, None)
        if order == 'race':
            await f.startup.aclose()
            assert original_slots == [0] and len(f.puts) == 1, (original_slots, f.puts)
            assert all(not queue.task_puts for _, _, _, queue in passes)
            print('JOIN sole receipt put', f.mode, f.puts, 'discovery windows',
                  [slots for _, _, slots, _ in passes], flush=True)
    assert all(not queue.has_unretired_puts() for _, _, _, queue in passes)
    observed = [(reason, running, [f.puts[i] for i in slots if i not in original_slots])
                for reason, running, slots, _ in passes]
    print('VALIDATION', f.mode, owner.reason, completed, errors, observed, flush=True)
    current = f.db_path.stat()
    assert owner.identity == (current.st_dev, current.st_ino)
    with closing(_reader(f)) as peer:
        audit = [json.loads(row[0]) for row in peer.execute(
            "SELECT payload FROM audit_log WHERE action='workflow_startup_validation' ORDER BY id")]
    assert [(e['outcome'], e['reason']) for e in audit] == [
        ('degraded', PENDING), ('unavailable' if owner.reason else 'validated', owner.reason)]
    if f.validation_order and order in VALIDATION_LOSERS:
        assert f.baseline == _watermark(f) and f.recovery_start == _attempts(f)
        assert not f.child_wake.called and not f.join_effects and not f.join_reads
        if f.scenario in RECOVERED_THEN:
            assert not f.advance_results and not f.clears
        if order not in ('invalid', 'exhaust'):
            assert owner.reason is None and completed == ['validated', 'finished'] and not errors
            if order in ('receipt', 'join'):
                with closing(_reader(f)) as peer:
                    assert f.replacement == peer.execute(
                        'SELECT active_chain,active_fanout,provider_session_id FROM tasks t '
                        'JOIN task_completion_recoveries r ON t.id=? WHERE r.task_id=?',
                        (f.parent, f.children[0])).fetchall()
            _idle(f)
            print('JOIN validated, displaced or undrained owner vetoed', f.mode, flush=True)
            return
    if f.loss in JOIN_BOOT:
        assert not errors and completed == ['validated', 'finished'] and owner.reason is None
        expected = [] if f.loss in ('join-double', 'join-rival') else [f.parent]
        assert observed == [(PENDING, False, []), (None, True, expected)]
        assert f.puts == expected and not f.inputs and not f.takes and not f.claims and not f.commits
        assert not f.child_wake.called and not f.join_reads and not f.join_effects
        print('JOIN paid validation first', f.mode, observed, flush=True)
    elif f.validation_order and order not in VALIDATION_LOSERS:
        assert not errors and completed == ['validated', 'finished'] and owner.reason is None
        assert len(passes) == 2 and not any(puts for _, _, puts in observed)
        assert not f.inputs and not f.takes and not f.claims and not f.commits
        if order == 'ready-first':
            assert not f.puts
            await f.startup.aclose()
        assert len(f.puts) == 1 and f.join_effects == f.puts, ('lost deferred join', f.mode, f.puts)
        assert f.queue._queue.qsize() == 1 and f.join_reads and f.child_wake.call_count == 1
        assert len({revision for revision, _ in f.join_reads}) == 1
        assert any(f.children[0] in keys for _, keys in f.join_reads)
        print('JOIN validation audit, one original effect', f.mode, f.join_effects, flush=True)
    elif f.scenario in ('early', 'late'):
        assert not errors and completed == ['validated', 'finished'] and owner.reason is None
        expected = ([(None, False, [f.parent]), (None, False, [])] if f.scenario == 'early'
                    else [(PENDING, False, []), (None, True, [f.parent])])
        assert observed == expected and f.queue._queue.qsize() == 1
    else:
        assert not completed and len(errors) == 1 and not f.puts and not f.inputs
        assert f.recovery_start == _attempts(f) and f.baseline == _watermark(f)
        if order == 'invalid':
            assert errors == ['initiator_source_outer_conflict'], errors
            assert owner.reason == 'coding_startup_validation_invalid' and f.org._startup_publication_held
            assert f.org.slug in state.broken_orgs and f.org.slug not in state.orgs
            assert state._startup_held_orgs[f.org.slug] is f.org and f.org._runner_admission_closed
        else:
            assert errors == ['deadline_interrupt'], errors
            assert owner.reason == EXHAUSTED and state.orgs[f.org.slug] is f.org
        _idle(f)


def _lineage(shell: dict, f: Any) -> None:
    """Two failed workers at 19 and 20 manual supersession edges, respectively."""
    from runtime.infrastructure.db.tasks import InvalidLineage, VerifiedRetry
    roots = [f.parent, *(f'prior-{i}' for i in range(1, 21))]
    f.lineage = tuple(roots[:20])
    f.remote, f.too_far = 'at-limit', 'outside-limit'
    agent = 's3_alt' if f.variant in RETRY_SELECTIONS else WORKER
    prior = dict(model_override='gpt-5-saved', reasoning_effort_override='low',
                 override_source='founder') if f.variant in RETRY_SELECTIONS else {}
    stamp = datetime.now(timezone.utc)
    with f.db._lock, f.conn:
        f.conn.execute('BEGIN IMMEDIATE').close()
        for i in range(20, 0, -1):
            key = roots[i]
            f.db._insert_task_uncommitted(shell['TaskRecord'](id=key, assigned_agent=MANAGER,
                brief='Earlier root', status='superseded', completed_at=stamp))
            if i >= 19:
                f.db._insert_task_uncommitted(shell['TaskRecord'](id=f.remote if i == 19 else f.too_far,
                    assigned_agent=agent, task_type='subtask', brief='Failed earlier work',
                    parent_task_id=key, status='failed', completed_at=stamp, **prior))
            f.db.insert_audit_log_uncommitted(key, 'founder', 'escalation_resolved',
                dict(decision='supersede', resolution_path='manual_break_glass'))
            f.db.insert_audit_log_uncommitted(key, 'founder', 'escalation_superseded',
                dict(successor_root=roots[i - 1], prior_block_kind='escalated', actor='founder'))
    assert f.db.verify_retry_link(f.parent, agent, f.too_far) == InvalidLineage('lineage_record_limit_20')
    assert f.db.verify_retry_link(f.parent, agent, f.remote) == VerifiedRetry(f.lineage)


def _failed_spawn(f: Any, delegate: Any, args: tuple, kwargs: dict) -> None:
    # The callback, step and decision claim are durable before this writer.
    # Fail the initial attribute audit with the new child visible only inside.
    before = _watermark(f)
    inserted = []
    audit = f.db.insert_audit_log_uncommitted

    def fail(key: str, actor: str, action: str, payload: dict) -> int:
        if action != 'task_attribute_set':
            return audit(key, actor, action, payload)
        assert f.conn.in_transaction and f.db._lock._is_owned()
        assert payload['new'] == {'present': True, 'value': 'private'}
        assert f.conn.execute('SELECT 1 FROM tasks WHERE id=?', (key,)).fetchone()
        assert f.conn.execute('SELECT 1 FROM task_attribute_initial_values WHERE task_id=?', (key,)).fetchone()
        inserted.append(key)
        raise sqlite3.OperationalError('private admission failure')

    with patch.object(f.db, 'insert_audit_log_uncommitted', fail):
        try:
            delegate(*args, **kwargs)
        except sqlite3.OperationalError as exc:
            assert str(exc) == 'private admission failure'
        else:
            raise AssertionError('attribute audit failure committed')
    key, = inserted
    assert not f.conn.in_transaction and before == _watermark(f)
    with closing(_reader(f)) as reader:
        reader.execute('BEGIN')
        assert reader.execute('SELECT status,block_kind FROM tasks WHERE id=?',
                              (f.parent,)).fetchone() == ('in_progress', None)
        assert reader.execute("SELECT id FROM audit_log WHERE task_id=? AND action='orchestration_step' "
                              "AND json_extract(payload,'$.step_number')=4", (f.parent,)).fetchone()
        for table in ('task_attribute_admissions', 'task_attribute_initial_values',
                      'task_attribute_value_events', 'audit_log'):
            assert not reader.execute('SELECT 1 FROM ' + table + ' WHERE task_id=?', (key,)).fetchone()
    assert not eligible(f.org.orchestrator, f.db.get_task(f.parent))
    assert not f.queue._queue.qsize()
    print('SPAWN rollback with saved step, no child or eligible return', key, flush=True)


def _sibling_bounds(f: Any, task: Any, manager: Any, owner: Any, entry: Any, business: Any) -> None:
    """Separate a complete busy read from overflow and from unrelated history."""
    from runtime.models import TaskRecord
    from runtime.orchestrator.task_pause import DeferredRootPause
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from runtime.workflows.coding_authority_history import CodingAuthorityHistoryError
    from runtime.workflows.sequential_history import _sql_budgets
    from runtime.workflows.sequential_refusals import HistoryRefusal

    assert f.db._lock._is_owned()
    before = _attempts(f)
    stage = 'selection' if owner is None else 'writer'
    observe = sequential_initiator.observe_dependencies
    # Tie the synthetic rows to each other, after the real first
    # carrier. Backdating them would change the revision evidence.
    stamp = datetime.now(timezone.utc)
    siblings = [f'private-sibling-{i}' for i in range(262)]
    seen, acquisitions = [], []
    fault = None

    def watch(sql: str) -> None:
        if not (sql.startswith('SELECT rowid FROM tasks ') and 'LIMIT 257' in sql):
            return
        conn, meter = _sql_budgets.get()[-1]
        assert conn is f.conn
        acquisitions.append((sql, meter, meter.accepted_rows))
        # Spend only the private probe's remaining allowance at the actual
        # key read. The unmodified reader and SQLite hook must refuse it.
        if fault == 'sql':
            meter.sql_limit = meter.sql_steps
        elif fault == 'deadline':
            meter.deadline = time.monotonic()
        elif fault == 'rows':
            meter.accepted_rows = 8192
        elif fault == 'bytes':
            meter.consumed += meter.remaining_bytes
        elif fault == 'work':
            meter.traversed = meter.traversal_limit

    def measured(*args: Any, **kwargs: Any) -> dict:
        try:
            state = observe(*args, **kwargs)
        except (ValueError, sqlite3.Error) as exc:
            cause = exc.__cause__
            if isinstance(cause, ReadExhaustion):
                assert cause.allowance is acquisitions[0][1]
                seen.append(cause.dimension)
            elif isinstance(exc, HistoryRefusal):
                seen.append(exc.code)
            elif isinstance(exc, CodingAuthorityHistoryError):
                seen.append('projection')
            raise
        seen.append((state['ordinary_task_ids'], state['ordinary_outstanding']))
        return state

    def blocked(expected: Any) -> None:
        outer = _ReadBudget()
        with _sql_budget(f.conn, outer), f.db.observe_trace(watch) as trace:
            if owner is None:
                assert not eligible(f.org.orchestrator, task, manager=manager)
            else:
                try:
                    business(owner, entry, manager)
                except DeferredRootPause:
                    pass
                else:
                    raise AssertionError('claim crossed live siblings')
            # Require restoration of the enclosing progress hook on refusal.
            with closing(f.conn.execute('SELECT count(*) FROM tasks WHERE length(id)>0')) as cursor:
                assert cursor.fetchone()[0] >= 256
            assert outer.sql_steps > 0
        assert not trace.failed and seen == [expected], (stage, fault, seen)
        assert _attempts(f) == before
        (query, meter, initial), = acquisitions
        if fault is None:
            width = 257 if expected == 'initiator_dependency_bounds' else 256
            assert meter.accepted_rows - initial >= width * 2
            with closing(f.conn.execute('EXPLAIN QUERY PLAN ' + query)) as plan:
                details = [row[-1] for row in plan]
            assert any('SEARCH tasks USING INDEX ' in line and
                       ('workflow_seq_live_children' in line or 'idx_tasks_parent' in line) for line in details), details
            print('SIBLING PLAN', stage, width, details, 'rows/work/bytes/steps', meter.accepted_rows,
                  meter.traversed, meter.consumed, meter.sql_steps, flush=True)
        else:
            print('SIBLING REFUSAL', stage, fault, seen[0], flush=True)
        seen.clear()
        acquisitions.clear()

    f.conn.execute('SAVEPOINT siblings').close()
    try:
        with patch.object(sequential_initiator, 'observe_dependencies', measured):
            for i, key in enumerate(siblings, 1):
                f.db._insert_task_uncommitted(TaskRecord(id=key, parent_task_id=f.parent,
                    assigned_agent=WORKER, team='engineering', task_type='subtask', brief='Other assignment',
                    created_at=stamp))
                if i == 256:
                    blocked((siblings[:i], siblings[:i]))
                    print('SIBLINGS', stage, i, 'busy', flush=True)
                    for fault in ('rows', 'work', 'bytes', 'deadline', 'sql'):
                        blocked(fault)
                    for fault, value in (('malformed', b'wrong storage'), ('oversize', 'x' * 1048577)):
                        f.conn.execute('UPDATE tasks SET team=? WHERE id=?', (value, key)).close()
                        blocked('projection')
                    f.conn.execute("UPDATE tasks SET team='engineering' WHERE id=?", (key,)).close()
                    fault = None
                if i == 257:
                    blocked('initiator_dependency_bounds')
                    print('SIBLINGS', stage, i, 'overflow', flush=True)
            with closing(f.conn.executemany("UPDATE tasks SET status='completed',completed_at=created_at "
                    "WHERE id=?", [(key,) for key in siblings])) as cursor:
                assert cursor.rowcount == 262
            assert eligible(f.org.orchestrator, task, manager=manager, invocation=owner)
            assert seen == [([], [])] and _attempts(f) == before
            print('SIBLINGS', stage, 262, 'settled', flush=True)
            # Retain one terminal and one live member. The live member
            # occurs in both the parent lookup and the join, exactly once.
            fanout = dict(manager_agent=MANAGER, children_ids=[siblings[1], siblings[0]], width=2)
            f.conn.execute("UPDATE tasks SET status='pending',completed_at=NULL WHERE id=?", (siblings[1],)).close()
            f.conn.execute('UPDATE tasks SET active_fanout=? WHERE id=?', (json.dumps(fanout), f.parent)).close()
            seen.clear()
            assert not eligible(f.org.orchestrator, task, manager=manager, invocation=owner)
            assert seen == [(siblings[:2], [siblings[1]])] and _attempts(f) == before
            print('SIBLINGS', stage, 'retained join', flush=True)
    finally:
        f.conn.execute('ROLLBACK TO siblings').close()
        f.conn.execute('RELEASE siblings').close()


def _dispatch_checks(f: Any, task: Any, manager: Any, owner: Any = None,
                     entry: Any = None, business: Any = None) -> None:
    if f.scenario == 'lineage-child':
        _lineage_checks(f, task, manager, owner, entry, business)
        return
    from runtime.orchestrator.ordinary_return import _Dispatch
    from runtime.orchestrator.task_pause import DeferredRootPause
    from runtime.workflows.sequential_refusals import HistoryRefusal
    stage = 'selection' if owner is None else 'writer'
    checks = [
        ('ordinary_live_generation', "UPDATE audit_log SET action='withheld' WHERE task_id=? "
         "AND action='authority_policy_v2_result_stage' AND json_extract(payload,'$.stage')='decision_applied'",
         (f.parent,)),
        ('ordinary_live_generation', "UPDATE audit_log SET payload=json_set(payload,'$.report_digest','drift') "
         "WHERE task_id=? AND action='authority_policy_v2_result_stage' "
         "AND json_extract(payload,'$.stage')='decision_applied'", (f.parent,)),
        ('ordinary_child_owner', "UPDATE tasks SET note='Delegated to other (child=wrong)' WHERE id=?", (f.parent,)),
        ('ordinary_child_ambiguous', "UPDATE tasks SET brief='other' WHERE id=?", (f.children[-1],)),
    ]
    if f.scenario in (*TERMINAL_RETURNS, HISTORICAL):
        child = f.children[-1]
        checks = [
            ('ordinary_child_owner', "UPDATE tasks SET note='wrong' WHERE id=?", (f.parent,)),
            ('ordinary_child_ambiguous', "UPDATE tasks SET brief='other' WHERE id=?", (child,)),
            ('ordinary_held', 'UPDATE task_pause_controls SET held=1,generation=generation+1 WHERE root_task_id=?',
             (getattr(f, 'outer', f.parent),)),
        ]
        if f.scenario == 'nested':
            for fault, change in (
                ('team', "team='other'"), ('actor', "assigned_agent='other'"),
                ('cancelled', 'cancelled_at=created_at'), ('superseded', "status='superseded'"),
                ('cycle', 'parent_task_id=id'), ('missing', "parent_task_id='absent'"),
                ('join', "active_fanout=json_set(active_fanout,'$.children_ids[1]','wrong')"),
            ):
                checks.append(('ordinary_ancestry', f'UPDATE tasks SET {change} WHERE id=?', (f.outer,), fault))
            checks.append(('ordinary_competing_owner', "UPDATE tasks SET parent_task_id='absent' WHERE id=?",
                           (f.outer,), 'non-root-control'))
            checks.append(('ordinary_control', 'UPDATE task_pause_controls SET root_task_id=? WHERE root_task_id=?',
                           (f.sibling, f.outer)))
        elif f.scenario == 'recovered-child':
            for fault, change in (
                ('claimed', "state='claimed'"), ('accepted', "state='callback_accepted'"),
                ('agent', "agent='other'"), ('origin', "origin_session_id='other'"),
                ('sid', "recovery_session_id='other'"), ('accepted-sid', "accepted_result_session_id='other'"),
                ('result', 'accepted_result_id=accepted_result_id-1'), ('settlement', 'settled_at=NULL'),
            ):
                checks.append(('ordinary_recovery', f'UPDATE task_completion_recoveries SET {change} WHERE task_id=?',
                               (child,), fault))
            for action, aggregate, value in (
                ('session_start', 'min', "agent='other'"), ('session_end', 'max', "agent='other'"),
                ('completion_report', 'min', "action='withheld'"),
                ('completion_report', 'max', "payload=json_set(payload,'$.confidence',1)"),
            ):
                code = 'ordinary_report_body' if 'confidence' in value else 'ordinary_recovery'
                checks.append((code, f'UPDATE audit_log SET {value} WHERE id=(SELECT {aggregate}(id) FROM audit_log '
                               'WHERE task_id=? AND action=?)', (child, action), aggregate, action))
        elif f.scenario in PRECLAIM:
            checks.extend([
                ('ordinary_failed_session', "UPDATE tasks SET note=note||' ' WHERE id=?", (child,), 'suffix'),
                ('ordinary_failed_session', "UPDATE tasks SET note='Completion recovery refused: deadline expired' "
                 "WHERE id=?", (child,), 'claimed-only'),
                ('ordinary_failed_session', "UPDATE audit_log SET payload=json_set(payload,'$.session_id','stale') "
                 "WHERE task_id=? AND action='task_native_launch_boundary'", (child,), 'boundary-sid'),
                ('ordinary_failed_session', "UPDATE audit_log SET payload=json_set(payload,'$.disposition',"
                 "'unclosed_preparation') WHERE task_id=? AND action='task_native_launch_boundary'",
                 (child,), 'contradictory-start'),
                ('ordinary_failed_session', "UPDATE audit_log SET payload=json_set(payload,'$.executor','other') "
                 "WHERE task_id=? AND action='session_start'", (child,), 'executor'),
                ('ordinary_failed_session', "UPDATE session_token_usage SET agent='other' WHERE task_id=?",
                 (child,), 'usage'),
                ('ordinary_failed_session', "UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) "
                 "WHERE task_id=? AND action='task_native_launch_boundary'", (child,), 'order'),
                ('ordinary_competing_owner', "INSERT INTO task_completion_recoveries(task_id,agent,origin_session_id,"
                 "recovery_session_id,provider_session_id,claimed_at,expires_at,state) SELECT id,assigned_agent,"
                 "current_session_id,'private','provider',created_at,completed_at,'claimed' FROM tasks WHERE id=?",
                 (child,), 'claimed'),
                ('ordinary_session_end', "UPDATE audit_log SET agent='other' WHERE task_id=? AND action='session_end'",
                 (child,), 'actor'),
                ('ordinary_session_end', "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                 "SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE task_id=? AND action='session_end'",
                 (child,), 'duplicate'),
            ])
        elif f.scenario in ATTRIBUTE_CASES:
            ids = _attribute_history(f, child, cleared=True)
            where = " WHERE task_id=? AND action='task_attribute_set' AND json_extract(payload,'$.definition_id')=?"
            duplicate = ("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                         "SELECT task_id,agent,action,payload,timestamp FROM audit_log" + where)
            checks.extend([
                ('ordinary_attribute_audit', "UPDATE audit_log SET payload=json_remove(payload,'$.note')" + where,
                 (child, ids['extra']), 'edit-note'),
                ('ordinary_attribute_count', duplicate, (child, ids['another']), 'duplicate-edit'),
                ('ordinary_attribute_audit', "UPDATE audit_log SET payload=json_set(payload,'$.definition_id','unknown')"
                 + where, (child, ids['extra']), 'unbacked-edit'),
            ])
            if f.scenario == 'attribute-edit':
                checks.extend([
                    ('ordinary_attribute_count', duplicate, (child, ids['label']), 'duplicate-admission'),
                    ('ordinary_attribute_count', "UPDATE audit_log SET action='missing'" + where,
                     (child, ids['label']), 'missing-admission'),
                    ('ordinary_attribute_audit', "UPDATE audit_log SET payload=json_set(payload,'$.definition_id',?)"
                     + where, (ids['another'], child, ids['label']), 'equal-count'),
                    ('ordinary_attribute_audit', "UPDATE audit_log SET payload=json_set(payload,'$.new.value',1)"
                     + where, (child, ids['label']), 'wrong-value'),
                    ('ordinary_attribute_count', "INSERT INTO task_attribute_value_events(task_id,definition_id,"
                     "definition_version,revision,old_present,new_present,new_value_json,actor_id,actor_kind,at,source) "
                     "SELECT task_id,definition_id,definition_version,2,0,1,new_value_json,actor_id,actor_kind,at,source "
                     "FROM task_attribute_value_events WHERE task_id=? AND source='admission'", (child,), 'surplus'),
                ])
        else:
            checks.extend([
                ('ordinary_no_launch', "UPDATE tasks SET note='failed' WHERE id=?", (child,), 'note'),
                ('ordinary_no_launch', 'UPDATE tasks SET orchestration_step_count=1 WHERE id=?', (child,), 'step'),
                ('ordinary_competing_owner', "INSERT INTO task_results(task_id,agent,session_id,created_at) "
                 "SELECT id,assigned_agent,'conflict',created_at FROM tasks WHERE id=?", (child,), 'result'),
            ])
            if f.scenario == HISTORICAL:
                for fault, change in (
                    ('missing-prefix', "action='withheld'"),
                    ('wrong-prefix', "payload=json_set(payload,'$.count',2)"),
                    ('wrong-first', "payload=json_set(payload,'$.refusal.exception_class','Other')"),
                    ('repeated-id', "payload=json_set(payload,'$.attempt_id',"
                     "(SELECT json_extract(payload,'$.attempt_id') FROM audit_log WHERE task_id=? "
                     "AND action='task_native_launch_boundary' ORDER BY id DESC LIMIT 1))"),
                ):
                    checks.append(('ordinary_no_launch', f'UPDATE audit_log SET {change} WHERE id=('
                        "SELECT min(id) FROM audit_log WHERE task_id=? AND action='task_native_launch_boundary')",
                        (child, child) if fault == 'repeated-id' else (child,), fault))
            for fault, change in (
                ('missing', "action='withheld'"), ('agent', "agent='other'"),
                ('owner', "payload=json_set(payload,'$.logical_owner','other')"),
                ('count', "payload=json_set(payload,'$.count',1)"),
                ('started', "payload=json_set(payload,'$.kind','started')"),
                ('unclosed', "payload=json_set(payload,'$.disposition','unclosed_preparation')"),
                ('cause', "payload=json_set(payload,'$.first_cause.stage','changed')"),
            ):
                checks.append(('ordinary_no_launch', f'UPDATE audit_log SET {change} WHERE task_id=? '
                               "AND action='task_native_launch_boundary' AND json_extract(payload,'$.count')=2",
                               (child,), fault))
    if f.scenario == 'spent':
        _sibling_bounds(f, task, manager, owner, entry, business)
        # Replay only the shape of a retired producer inside each savepoint.
        # Its settled flag says nothing about surviving cleanup obligations.
        store = f.db._task_pause_store
        journal = store.row_uncommitted(f.parent)['journal']
        older = next(tail['native_entry'] for inv, tail in f.tails
                     if inv.task.id == f.parent and inv.session_id != f.previous)
        unknown = dict(older, phase='unknown', context=dict(older['context'],
                       execution_unknown=True, producer_settled=True))
        update = 'UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=?'
        checks.append(('ordinary_producer_busy', update, (json.dumps(dict(journal,
                       entries=[unknown, *journal['entries']])), f.parent)))
        if owner is not None:
            live, = journal['entries']
            assert live['id'] == owner.identity and live['phase'] == 'prepared'
            assert live == entry and live['retry']['ordinal'] == 0 and not live['context']
            previous = dict(live['retry'], ordinal=1, budget=1, schedule=[0])
            for name, entries in (
                ('missing', []),
                ('unknown', [dict(live, phase='unknown')]),
                ('agent', [dict(live, agent=WORKER)]),
                ('execution', [dict(live, context=dict(execution_unknown=True))]),
                ('settled', [dict(live, context=dict(execution_unknown=True, producer_settled=True))]),
                ('tag', [dict(live, owner_identity=dict(authority_v2_generation='stale'))]),
                ('fingerprint', [dict(live, fingerprint=dict(live['fingerprint'], count=0))]),
                ('prior', [dict(live, retry=previous)]),
                ('capture', [dict(live, captured_generation=1)]),
                ('started', [dict(live, started_at=previous['enqueued_at'])]),
            ):
                checks.append(('ordinary_preparation', update,
                               (json.dumps(dict(journal, entries=entries)), f.parent), name))
        checks.append(('ordinary_attribute_count', "UPDATE audit_log SET task_id='wrong' WHERE task_id=? "
                       "AND action='task_attribute_set'", (f.children[0],)))
    if len(f.children) == 2:
        # With the first child's start withheld neither candidate is excluded
        # by a positive pre-step start. The parent note still names the second.
        checks.append(('ordinary_child_ambiguous', "UPDATE audit_log SET task_id='wrong' WHERE task_id=? "
                       "AND action='session_start'", (f.children[0],)))
        prior, current = f.children
        checks.extend([
            ('ordinary_child_owner', 'UPDATE tasks SET note=? WHERE id=?',
             (f'Delegated to {WORKER} (child={prior})', f.parent)),
            ('ordinary_child_ambiguous', "UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) "
             "WHERE task_id=? AND action='session_start'", (prior,)),
            ('ordinary_child_ambiguous', 'UPDATE tasks SET parent_task_id=? WHERE id=?', (prior, current)),
            ('ordinary_start', "UPDATE tasks SET current_session_id='different' WHERE id=?", (current,)),
            ('ordinary_report_body', "UPDATE audit_log SET payload=json_set(payload,'$.confidence',1) "
             "WHERE task_id=? AND action='completion_report'", (current,)),
            ('ordinary_control', 'UPDATE task_pause_controls SET root_task_id=? WHERE root_task_id=?',
             (current, f.parent)),
            ('ordinary_held', 'UPDATE task_pause_controls SET held=1,generation=generation+1 WHERE root_task_id=?',
             (f.parent,)),
            ('ordinary_competing_owner', "INSERT INTO manager_supersessions(predecessor_task_id,"
             "successor_task_id,original_root_task_id,actor_agent,actor_session_id,rationale,attestation_evidence,"
             "predecessor_brief,successor_brief,predecessor_brief_sha256,successor_brief_sha256,created_at) "
             "VALUES(?,?,?,?,?,'conflict','{}','','','','',?)",
             (f.parent, prior, f.parent, MANAGER, f.previous, datetime.now(timezone.utc).isoformat())),
        ])
        for key in (f.parent, current):
            checks.extend([
                ('ordinary_competing_owner', "INSERT INTO jobs(id,task_id,agent_name,title,script_text,"
                 "interpreter,status,created_at) SELECT 'JOB-private',id,assigned_agent,'private','','bash',"
                 "'running',created_at FROM tasks WHERE id=?", (key,)),
                ('ordinary_competing_owner', "INSERT INTO task_completion_recoveries(task_id,agent,origin_session_id,"
                 "recovery_session_id,provider_session_id,claimed_at,expires_at,state) SELECT id,assigned_agent,"
                 "current_session_id,'private','provider',created_at,coalesce(completed_at,created_at),? FROM tasks "
                 "WHERE id=?", ('callback_accepted' if key == current else 'claimed', key)),
            ])
    if f.variant == 'plain-prior-stop' and f.prior:
        checks = [('ordinary_child_owner', 'UPDATE tasks SET note=? WHERE id=?',
                   (f'Delegated to {WORKER} (child={f.older})', f.parent))]
        if f.prior != 'failed':
            for name, (sql, args) in _prior_damage(f).items():
                checks.append(('prior', sql, args, name))
            if hasattr(f, 'old_work'):
                checks.append(('ordinary_producer_busy', None, (), 'prior-retained'))
        else:
            assert f.db.get_task(f.children[0]).revisit_of_task_id == f.older
            checks.append(('ordinary_child_ambiguous', 'UPDATE tasks SET revisit_of_task_id=NULL WHERE id=?',
                           (f.children[0],)))
    elif f.variant == 'plain-prior-stop':
        checks = [
            ('ordinary_join_member' if f.gate else 'ordinary_child_ambiguous',
             "DELETE FROM audit_log WHERE task_id=? AND action='task_cancelled'", (f.older,)),
            ('ordinary_child_ambiguous', "UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) "
             "WHERE task_id=? AND action='task_cancelled'", (f.older,)),
            ('ordinary_child_owner', 'UPDATE tasks SET note=? WHERE id=?',
             (f'Delegated to {WORKER} (child={f.older})', f.parent)),
        ]
    prove = _Dispatch.prove
    reached = []

    def checked(proof: Any, *args: Any, **kwargs: Any) -> tuple:
        try:
            identity = prove(proof, *args, **kwargs)
            reached.append(identity[11][0])
            return identity
        except HistoryRefusal as exc:
            reached.append(exc.code)
            raise
        except ValueError as exc:
            reached.append(str(exc))
            raise

    before = _attempts(f)
    for code, sql, args, *fault in checks:
        reached.clear()
        f.conn.execute('SAVEPOINT dispatch_fault').close()
        try:
            if f.scenario == 'nested' and fault == ['missing']:
                # A control on a non-root independently vetoes the walk.
                # Isolate the missing ancestor without changing the prepared
                # task's fingerprint. Keep the displaced-control case above.
                with closing(f.conn.execute('UPDATE task_pause_controls SET root_task_id=? WHERE root_task_id=?',
                                            (f.sibling, f.outer))) as control:
                    assert control.rowcount == 1
            if sql is not None:
                with closing(f.conn.execute(sql, args)) as cur:
                    assert cur.rowcount == 1
            if f.scenario == HISTORICAL and fault and fault[0] in (
                    'missing-prefix', 'wrong-prefix', 'wrong-first', 'repeated-id'):
                suffix = f.conn.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? "
                    "AND action='task_native_launch_boundary' ORDER BY id DESC LIMIT 3", (child,)).fetchall()
                assert [list(row) for row in reversed(suffix)] == f.old_image[-1][1:]
            writes = f.conn.total_changes
            with patch.object(_Dispatch, 'prove', checked), ExitStack() as adverse:
                if fault == ['prior-retained']:
                    assert f.old_work.item[1] == f.debtor and f.old_work.invocation is None
                    adverse.enter_context(patch.object(f.queue, '_native_work', {*f.queue._native_work, f.old_work}))
                    adverse.enter_context(patch.object(f.org, '_native_task_users', {*f.org._native_task_users, f.old_work}))
                if owner is None:
                    assert not eligible(f.org.orchestrator, task, manager=manager), (code, reached, *fault)
                else:
                    try:
                        business(owner, entry, manager)
                    except DeferredRootPause:
                        assert owner.return_reason == {
                            'ordinary_held': 'held', 'ordinary_producer_busy': 'producer',
                        }.get(code, 'owner')
                    else:
                        raise AssertionError(('accepted stale delegation', code, *fault))
            if code == 'prior':
                assert len(reached) == 1 and reached[0].startswith('ordinary_'), (stage, reached, *fault)
                if fault == ['displaced-feedback']:
                    assert reached == ['ordinary_feedback_pair'], (stage, reached)
                    print('HISTORY displaced pairing refused', f.mode, stage, f.hole, flush=True)
                if fault == ['unassigned-settled']:
                    assert reached == ['ordinary_feedback_allocation'], (stage, reached)
            else:
                assert reached == [code], (code, reached, *fault)
            assert _attempts(f) == before and f.conn.total_changes == writes
            table = sql.split()[2 if sql.startswith('INSERT') else 1].split('(')[0] if sql else 'registrations'
            print('DISPATCH veto', stage, task.orchestration_step_count, reached[0], table, *fault, flush=True)
        finally:
            f.conn.execute('ROLLBACK TO dispatch_fault').close()
            f.conn.execute('RELEASE dispatch_fault').close()
    if f.scenario == 'spent':
        assert store.row_uncommitted(f.parent)['journal'] == journal
        if owner is not None:
            # A failed cleanup latches locally even when its journal write rolled back.
            reservation = owner.move_reservation
            for field, value in (('cleanup_failed', True), ('possible_launch', True),
                                 ('owner_live', False), ('session_id', f.previous)):
                reached.clear()
                writes = f.conn.total_changes
                assert getattr(reservation, field) != value
                with patch.object(reservation, field, value), patch.object(_Dispatch, 'prove', checked):
                    try:
                        business(owner, entry, manager)
                    except DeferredRootPause:
                        assert owner.return_reason == 'owner'
                    else:
                        raise AssertionError(('accepted stale reservation', field))
                assert reached == ['ordinary_preparation'] and _attempts(f) == before
                assert f.conn.total_changes == writes and getattr(reservation, field) != value
                print('RESERVATION veto', stage, field, flush=True)
            assert entry == live and store.row_uncommitted(f.parent)['journal'] == journal
    if len(f.children) == 2:
        # Keep the earlier structural carrier first for revision accounting.
        # Vary the worker pair independently of the genuine causal audit.
        times = dict(f.conn.execute('SELECT id,created_at FROM tasks WHERE id IN (?,?)', (prior, current)))
        assert times[prior] < times[current]
        for order, stamp in (('tied', times[prior]), ('reversed', times[current])):
            reached.clear()
            f.conn.execute('SAVEPOINT worker_clock').close()
            try:
                f.conn.executemany('UPDATE tasks SET created_at=? WHERE id=?',
                                   [(stamp, prior), (times[prior], current)]).close()
                with patch.object(_Dispatch, 'prove', checked):
                    assert eligible(f.org.orchestrator, task, manager=manager, invocation=owner)
                assert reached == [current] and before == _attempts(f)
                print('CLOCK ORDER', stage, order, prior, current, flush=True)
            finally:
                f.conn.execute('ROLLBACK TO worker_clock').close()
                f.conn.execute('RELEASE worker_clock').close()
        assert dict(f.conn.execute('SELECT id,created_at FROM tasks WHERE id IN (?,?)', (prior, current))) == times
    f.lineage_checks.append(stage)


def _lineage_checks(f, task, manager, owner=None, entry=None, business=None):
    from runtime.infrastructure.db.tasks import InvalidLineage, VerifiedRetry
    from runtime.orchestrator.task_pause import DeferredRootPause
    stage = 'selection' if owner is None else 'writer'
    before = _attempts(f)
    for reason, sql, args in (
        ('manager_mismatch', "UPDATE tasks SET assigned_agent='other' WHERE id=?", (f.lineage[10],)),
        ('lineage_cycle', "UPDATE audit_log SET task_id=? WHERE action='escalation_superseded' AND task_id=?",
         (f.parent, f.lineage[10])),
        ('competing_successors', "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
         "VALUES (?,'founder','escalation_superseded',?,?)", (f.lineage[1],
         json.dumps(dict(successor_root=f.lineage[2])), datetime.now(timezone.utc).isoformat())),
    ):
        f.conn.execute('SAVEPOINT lineage_fault').close()
        try:
            with closing(f.conn.execute(sql, args)) as cur:
                assert cur.rowcount == 1
            assert f.db.verify_retry_link(f.parent, WORKER, f.remote) == InvalidLineage(reason)
            if owner is None:
                assert not eligible(f.org.orchestrator, task, manager=manager)
            else:
                try:
                    business(owner, entry, manager)
                except DeferredRootPause:
                    assert owner.return_reason == 'owner'
                else:
                    raise AssertionError(('accepted changed lineage', reason))
            assert _attempts(f) == before
            print('LINEAGE veto', stage, reason, flush=True)
        finally:
            f.conn.execute('ROLLBACK TO lineage_fault').close()
            f.conn.execute('RELEASE lineage_fault').close()
        assert f.db.verify_retry_link(f.parent, WORKER, f.remote) == VerifiedRetry(f.lineage)
    f.lineage_checks.append(stage)


def _pending_input(f: Any, task: Any, sid: str, binding: dict, prompt: str, *, tagged: bool = False) -> None:
    from runtime.workflows.sequential_refusals import HistoryRefusal
    old = f.entries[-1][2]
    step = task.orchestration_step_count
    assert step in ((4,) if tagged or f.scenario == 'lineage-child' else (5, 6)) and old != sid and old not in prompt
    owner, = [call for call in f.commits if call.session_id == sid]
    assert owner.admitted and owner.owner == ('v2' if tagged else 'ordinary') and owner.task.status == 'pending'
    assert owner.task.current_session_id == old and owner.task.block_kind is None
    if tagged:
        assert owner.metadata['authority_v2_generation'] == f.generation
        assert not f.claims.count((f.parent, 'pending', None, step))
        with closing(_reader(f)) as reader:
            assert reader.execute('SELECT state,next_session_id FROM authority_policy_v2_recovery_notifications '
                'WHERE notification_id=?', (f.generation,)).fetchall() == [('settled', sid)]
            assert reader.execute('SELECT state,generation_id FROM authority_policy_v2_root_dispatch').fetchall() == [
                ('admitted', f.generation)]
            assert reader.execute('SELECT lifecycle_state,spending_result_id,decision_state FROM '
                'authority_policy_v2_continue_envelopes').fetchall() == [('active', None, None)]
        assert f.org.sessions.get_by_session(sid) == (f.parent, MANAGER)
    else:
        assert f.claims.count((f.parent, 'pending', None, step)) == 1
    assert f.inputs.count((f.parent, MANAGER, sid)) == 1 and f.handles[sid].poll() is None
    assert f.snapshots.count(sid) == 1 and binding['session_id'] == sid
    with closing(_reader(f)) as reader:
        row, = reader.execute('SELECT binding_id FROM authority_policy_v2_session_bindings '
                              'WHERE root_task_id=? AND manager_agent=? AND manager_session_id=?',
                              (f.parent, MANAGER, sid))
        assert row == (binding['binding_id'],)
        assert not reader.execute('SELECT 1 FROM task_results WHERE session_id=?', (sid,)).fetchone()
    preview, final = [row for row in f.builds if row[0] == old]
    assert preview == (old, ('pending', old), [], '')
    assert final[:3] == (old, ('in_progress', sid), [(f.parent, MANAGER, sid)])
    with f.db.coherent_read_view() as conn:
        try:
            sequential_initiator.delivered_page(conn, f.parent, MANAGER, old)
        except HistoryRefusal as exc:
            assert exc.code == 'initiator_session_conflict'
        else:
            raise AssertionError('former session read the correction delivery')
        page = sequential_initiator.delivered_page(conn, f.parent, MANAGER, sid)
    assert f.pages[sid] == page == dict(notifications=[], cursor=None)
    header = 'Workflow events (stored delivery for this session):\n'
    assert prompt.count(header) == 1 and final[3].startswith('\n' + header)
    rendered = json.loads(prompt.split(header)[1].splitlines()[0])
    assert rendered == json.loads(final[3].splitlines()[-1]) and rendered['page'] == page
    assert not rendered['ordinary_outstanding'] and not rendered['unfinished_runs']
    _prior_steps(f, prompt)
    print('TAGGED before POST' if tagged else 'CORRECTION before POST', step, 'no preview read, previous refused, one fresh delivery', flush=True)


def _feedback(f: Any, step: int, reason: str, before: dict, children: list[str]) -> None:
    _settled(f, f.entries[-1][2])
    parent = f.db.get_task(f.parent)
    assert parent.current_session_id == f.entries[-1][2]
    assert (parent.status, parent.block_kind, parent.revision_count, parent.orchestration_step_count) == (
        'pending', None, 0, step)
    after = _watermark(f)
    assert f.children == children and len(after['results']) == len(before['results']) + 2
    assert [t[0] for t in after['tasks']] == [t[0] for t in before['tasks']]
    feedback = [r['payload']['decision'] for r in f.db.get_audit_logs(f.parent)
                if r['action'] == 'orchestration_step' and r['payload']['step_number'] == step]
    assert [d['action'] for d in feedback] == ['delegate', 'feedback']
    text = feedback[-1]['reason']
    assert reason in text
    assert f.conn.execute("SELECT count(*) FROM task_results WHERE task_id=? AND session_id='' "
                          "AND output_summary=?", (f.parent, text)).fetchone()[0] == 1
    (_, target, metadata), = f.queue._queue._queue
    assert target == f.parent and not metadata
    print('FEEDBACK', f.mode, step, reason, 'no child or revision', flush=True)


async def _retry_after_failure(f: Any) -> None:
    failed, = f.children
    f.actions[:0] = ['missing-link', 'invalid-link', 'retry']
    for step, action, reason in ((4, 'missing-link', 'retry_link_required'), (5, 'invalid-link', 'retry_not_failed')):
        before = _watermark(f)
        await _advance(f, action)
        _feedback(f, step, reason, before, [failed])
        await _periodic(f)
        assert f.queue._queue.qsize() == 1
    await _advance(f, 'retry')
    _settled(f, f.entries[-1][2])
    old, fresh = f.children
    assert old == failed and old != fresh and f.db.get_task(fresh).revisit_of_task_id == old
    parent = f.db.get_task(f.parent)
    assert parent.revision_count == 0 and parent.orchestration_step_count == 6
    f.previous, f.step = parent.current_session_id, parent.orchestration_step_count
    await _advance(f, 'child')
    _settled(f, f.entries[-1][2])
    assert f.db.get_task(fresh).status == 'completed' and f.db.get_task(old).status == 'failed'
    assert not run_step._current_unresolved_failed_leaves(f.org.orchestrator, [f.db.get_task(old)], parent)
    assert _queued_return(f).identity[11][0] == fresh
    before = _watermark(f), _attempts(f)
    await _advance(f, 'loss', drop=True)
    await _drained(f)
    _no_entry(f, *before)
    await _periodic(f)
    assert _queued_return(f).identity[11][0] == fresh
    print('RETRY linked', f.mode, old, fresh, 'original retired', flush=True)


def _applied_receipt(f: Any, reader: sqlite3.Connection) -> None:
    rows = reader.execute('SELECT d.generation_id,e.result_id,e.spending_result_id,d.state,e.lifecycle_state,'
        'e.decision_state,n.state,n.next_session_id FROM authority_policy_v2_root_dispatch d '
        'JOIN authority_policy_v2_continue_envelopes e USING(root_task_id,envelope_id) '
        'JOIN authority_policy_v2_recovery_notifications n USING(root_task_id,envelope_id,result_id) '
        'WHERE n.notification_id=d.generation_id AND d.root_task_id=?', (f.parent,)).fetchall()
    first, = [sid for action, _, sid, result in f.entries if action == 'delegate' and result == f.spawn[0]]
    assert rows == [(*f.receipt, 'retired', 'consumed', 'applied', 'settled', first)]
    stages = [json.loads(raw) for raw, in reader.execute(
        "SELECT payload FROM audit_log WHERE action='authority_policy_v2_result_stage' ORDER BY id")]
    assert [a['stage'] for a in stages if a.get('spending_result_id') == f.spawn[0]] == [
        'spent', 'decision_claimed', 'decision_applied']


async def _later(f: Any) -> None:
    f.actions.insert(0, 'delegate')
    await _advance(f, 'delegate')
    _, _, f.previous, result = f.entries[-1]
    _settled(f, f.previous)
    prior, current = f.children
    assert prior != current and result > f.spawn[0]
    print('LATER first child and revision', f.first_child, f.revisions, flush=True)
    assert f.first_child[0] not in f.children and f.first_child[1] != WORKER
    assert f.revisions == (0, 0, 0)
    parent = f.db.get_task(f.parent)
    f.step = parent.orchestration_step_count
    assert f.step == 5 and parent.current_session_id == f.previous
    assert f.db.authority_policy_v2_completion_dispatch_context(
        root_task_id=f.parent, result_row_id=result).kind == 'later'
    with closing(_reader(f)) as reader:
        _applied_receipt(f, reader)
    await _advance(f, 'child')
    _settled(f, f.entries[-1][2])
    assert f.db.get_task(current).status == 'completed'
    assert _queued_return(f).identity[11][0] == current
    before = _watermark(f), _attempts(f)
    await _advance(f, 'loss', drop=True)
    await _drained(f)
    _no_entry(f, *before)
    from runtime.orchestrator.prompt_loader import load_agent_with_revision
    manager = load_agent_with_revision(f.org.orchestrator._paths, MANAGER)
    assert manager is not None
    with f.db._lock:
        _dispatch_checks(f, parent, manager)
    await _periodic(f)
    assert _queued_return(f).identity[11][0] == current
    print('LATER ordinary delegate', result, prior, current, flush=True)


async def _at_cap(f: Any) -> None:
    assert f.org.orchestrator._notifier is None
    before = _watermark(f)
    f.actions = ['retry']
    await _advance(f, 'retry')
    _settled(f, f.entries[-1][2])
    await _drained(f)
    parent = f.db.get_task(f.parent)
    assert (parent.status, parent.block_kind, parent.revision_count, parent.orchestration_step_count) == (
        'escalated', None, 1, 5)
    assert len(f.children) == 2 and f.db.get_task(f.failed_child).status == 'failed'
    events = f.db.get_audit_logs(f.parent)
    raised, = [r for r in events if r['action'] == 'escalation']
    hook, = [r for r in events if r['action'] == 'authority_hook']
    assert raised['payload']['reason'] == parent.note == 'iteration_budget_exhausted: revise budget (1 rounds) exhausted'
    assert hook['payload']['causal_escalation_audit_id'] == raised['id']
    assert hook['payload']['reason_code'] == 'runtime_revise_budget_exhausted'
    assert not f.evaluations and not f.refusals
    f.notified.assert_called_once()
    after = _watermark(f)
    assert len(after['tasks']) == len(before['tasks']) == 8 and len(after['results']) == 11
    await _periodic(f)
    await _drained(f)
    assert after == _watermark(f)
    print('CAP stopped', f.mode, 'revision 1, no third child', flush=True)


async def _held_event_boot(f: Any) -> None:
    """A startup hint for a still-ready event grants no right to launch while held."""
    from runtime.orchestrator.task_pause import discover_root_pause_work

    def control() -> tuple:
        with closing(_reader(f)) as peer:
            assert not peer.execute("SELECT 1 FROM audit_log WHERE task_id=? AND "
                "action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'",
                (f.parent,)).fetchone()
            return peer.execute('SELECT held,generation,release_pending_generation FROM task_pause_controls '
                                'WHERE root_task_id=?', (f.parent,)).fetchone()

    assert f.owned == [('seq_source_wait_set', True)]
    assert control() == (1, 1, None) and f.puts == [f.parent] and not f.takes
    assert f.queue.untagged_pending('scratch', f.parent)
    event = _event_identity(f)
    await _without_callback(f, f.parent)
    assert not f.inputs and not f.claims and not f.commits
    assert f.takes == f.puts == [f.parent] and f.baseline == _watermark(f)
    assert control() == (1, 1, None) and event == _event_identity(f)
    print('REFUSAL held startup hint retired without claim or debit', f.scenario, flush=True)

    assert f.db._task_pause_store.control(f.parent, held=False, expected_generation=1,
                                           actor='founder', sessions=f.org.sessions)
    assert control() == (0, 2, 2)
    assert await discover_root_pause_work(f.org, f.queue, f.parent, 2)
    assert control() == (0, 2, None) and f.queue.untagged_pending('scratch', f.parent)
    if f.scenario == 'unread-held':
        assert f.step == 1 and len(_unread(f)) == 1
        # The resumed wait spends the original notice before the drained wake.
        f.step = 2
        f.actions.insert(0, 'wait')
        await _advance(f, 'wait')
        assert _event_identity(f)[:3] == (f.entries[-1][2], 2, f.entries[-1][3])
    assert f.step == 2 and not _unread(f)
    await _advance(f, 'done')
    assert f.db.get_task(f.parent).status == 'completed' and not f.actions
    assert control() == (0, 2, None) and f.takes == f.puts and not f.queue._queue.qsize()
    print('REFUSAL resumed original event through done', f.scenario, flush=True)


async def _finish(f: Any) -> None:
    if f.loss in ('unpaid', 'prior-unpaid'):
        await _unpaid_join(f)
        return
    if f.loss in JOIN_BOOT and f.phase == 'boot':
        if f.loss in ('join-double', 'join-rival'):
            await _competing_joins(f)
            return
        if f.loss == 'join-pending' and f.variant not in PAIRED_BOOT:
            await f.startup.aclose()
    elif f.loss.startswith('join-'):
        if f.variant in TERMINAL_CASES:
            assert f.scenario in (*RECOVERED_FANOUT, 'direct-terminal', 'joint')
        else:
            assert f.scenario in ('recovered-then', 'recovered-final', 'recovered-last')
        assert f.phase == 'intact' and f.step == (4 if f.variant in HISTORY or f.prior else 3) and not _unread(f)
        await _refusals(f, f.parent)
        if f.variant in TERMINAL_CASES:
            if getattr(f, 'drift', None) == 'after-capture':
                assert f.restored_label['version'] == 3
            if f.gate:
                assert f.gate.removeprefix('late-') in ('debit', 'failure')
                assert f.gate.removeprefix('late-') in f.custody_reads
            else:
                assert f.challenges == (['debit', 'failure'] if f.loss == 'join-prepared' else ['debit'])
            assert f.actions == ['done']
            if f.loss not in LIVE_RELEASE:
                assert f.takes.count(f.parent) == f.step + 1
                return
            assert f.variant == 'sole-match' and f.takes.count(f.parent) == f.step + (1 if f.loss == 'join-sweep' else 2)
        if f.variant in PAID_CONTROLS and f.variant.startswith('cancel-'):
            assert f.db.get_task(f.parent).status == 'cancelled' and f.actions == ['done']
            return
        if f.variant in FAILED_TAKES:
            assert f.retained_failure in f.queue._native_work and f.actions == ['done']
            return
        if f.variant in LOST_CALLBACK:
            assert f.lost_runner in f.org._runner_tasks and f.actions == ['done']
            return
        if f.loss not in JOIN_RELEASE or f.loss in JOIN_BOOT:
            return
    if f.scenario in HELD_EVENTS and f.phase == 'boot':
        await _held_event_boot(f)
        return
    if f.scenario == JOIN_EVENT:
        await _event_across_join(f)
        return
    if f.scenario in ('manager-capacity', 'manager-prepared', *UNTAGGED_REFUSALS):
        await _refusals(f, f.parent)
        return
    if f.phase == 'boot' and f.variant in PAIRED_BOOT:
        assert sorted(f.owned) == [(key, 'seq_source_wait_set', True) for key in f.targets]
        _parked(f)
    elif f.phase in ('boot', 'periodic'):
        if f.phase == 'boot':
            assert f.owned == [('seq_source_wait_set', True)], f.owned
            if f.scenario == 'tail':
                sources, controls = f.keys
                print('PAGE', f.mode, f.source_pages, f.control_pages, flush=True)
                assert f.source_pages == [('', sources[-1], sources), (sources[31], sources[-1], sources[32:])]
                assert f.control_pages == [('', controls[:32])]
                assert f.puts == [f.parent]
        wakes = sum(call.args[0] == f.parent for call in f.wake.call_args_list)
        assert wakes, 'target never reached by recovery'
        print('RECOVERY', f.mode, 'wakes', wakes, 'observations', f.examinations, 'owned', f.owned,
              'pending', f.queue._queue.qsize(),
              'parent puts/takes', f.puts.count(f.parent), f.takes.count(f.parent),
              'inbox pending', bool(observation(f.db, f.parent)['pending']), flush=True)
        examined = tuple(f.examinations)
        _parked(f)
        if not f.queue._queue.qsize():
            healthy = ('pending', False, False, [], None)
            assert healthy in examined, 'no healthy examination'
            assert any(answer is None and healthy in reads for answer, reads in f.wake_reads), f.wake_reads
            assert f.baseline == _watermark(f)
            assert not f.errors and f.puts == f.takes
            _idle(f)
            assert f.recovery_start == _attempts(f)
            if f.scale is not None:
                f.clock.append(('censored', f.parent, time.monotonic_ns()))
            print('MISS', f.mode, 'eligible, no new put/take/input/claim/commit/snapshot, unchanged DB',
                  f.recovery_start, flush=True)
            raise AssertionError(f'{f.mode}: examined eligible manager but lost ordinary return')
    if f.scenario == 'capped-child':
        await _at_cap(f)
        return
    if f.phase == 'boot' and f.gate in ('tagged-put-conflict', 'tagged-stale'):
        assert f.variant == 'plain-prior-stop' and f.step == 4 and f.puts == [f.parent]
        assert not f.takes and not f.inputs and _watermark(f) == f.baseline
        repair = _queued_return(f)
        assert repair.repair and repair.identity[11][0] == f.children[0] and not _unread(f)
        f.older, = [key for key in f.db.get_children(f.parent) if f.db.get_task(key).status == 'cancelled']
        from runtime.orchestrator.canonical_roster import canonical_roster
        from runtime.orchestrator.prompt_loader import load_agent_with_revision
        with canonical_roster(f.org.orchestrator._paths.root):
            manager = load_agent_with_revision(f.org.orchestrator._paths, MANAGER)
            with f.db._lock:
                _dispatch_checks(f, f.db.get_task(f.parent), manager)
        print('CUSTODY independent tagged boot after veto', f.mode, f.parent, f.older, flush=True)
    elif f.gate in ('tagged-put-conflict', 'tagged-pair-select'):
        await _drained(f)
        return
    if 'pair-' in f.gate:
        f.before_veto = _watermark(f), _attempts(f)
        await _without_callback(f, f.parent)
        assert f.db.get_task(f.parent).block_kind == 'delegated' and not _unread(f)
        await _drained(f)
        return
    if f.gate in ('live-retry', 'late-prepare', 'late-claim', 'late-stop'):
        before = _watermark(f), _attempts(f)
        await _without_callback(f, f.parent)
        _no_entry(f, *before)
        assert f.puts == f.takes and f.db.get_task(f.parent).block_kind == 'delegated'
        assert not f.queue._pending_counts and f.actions == ['done']
        return
    if f.gate == 'tagged-stale' and f.phase == 'intact':
        before = _watermark(f), _attempts(f)
        await _without_callback(f, f.parent)
        _no_entry(f, *before, puts=1, takes=2)
        assert f.db.get_task(f.parent).block_kind == 'delegated' and f.actions == ['done']
        assert not f.queue._pending_counts and f.puts == f.takes
        return
    if f.gate == 'thread':
        await f.worker_stack.enter_async_context(_thread_user(f))
    if f.scenario == 'retry-child':
        await _retry_after_failure(f)
    if f.scenario == 'later':
        await _later(f)
    if f.phase == 'mail':
        await _next_delegation(f)
        if f.scenario == LATE_EVENT:
            return
    elif f.phase == 'collision':
        await _collision(f)
    elif f.phase == 'intact' and f.scenario in ('ordered8', 'eligibility', 'prepared', 'writer'):
        await _capture_order(f)
    elif f.variant in (*EARLY_TAKES, *CLOSING_PAIR, 'pipeline-close'):
        assert not f.actions and f.entries[-1][:2] == ('done', f.parent)
    elif f.loss == 'join-taken':
        await _taken_join(f)
    elif f.variant in ('absent-binding', 'sparse-binding', *CARRIER_RANGES):
        with ExitStack() as selection:
            _observe_bindings(selection, f)
            await _advance(f, f.ending)
        _check_bindings(f)
    elif f.loss == 'join-sweep':
        from runtime.orchestrator import task_pause
        eligible = task_pause.eligible
        observed = []

        def deciding(orch: Any, task: Any, **kwargs: Any) -> bool:
            owner = kwargs.get('invocation')
            if owner and owner.join_owner and task.id == f.parent and kwargs.get('manager'):
                gate = 'claim' if owner.commit_entered else 'pre-stage'
                assert f.conn.in_transaction and owner.prepare_complete == owner.commit_entered
                _join_comparisons(f, owner, gate, lambda: eligible(orch, task, **kwargs))
                observed.append(gate)
            return eligible(orch, task, **kwargs)

        with patch.object(task_pause, 'eligible', deciding):
            await _advance(f, f.ending)
        assert observed == ['pre-stage', 'claim']
    else:
        await _advance(f, f.ending)
    if f.scenario == 'recovered-child' and f.phase == 'boot':
        # A second permit is owed to the late original. It must retire through
        # native dispatch without another input, binding, claim or durable effect.
        original = _queued_return(f)
        before = _watermark(f), _attempts(f)
        f.permits.release()
        await _worker_returned(f)
        _no_entry(f, *before)
        assert len(f.deliveries) == 2 and f.deliveries[-1] is original
        print('RECOVERED boot late original retired without effect', f.parent, flush=True)
    if f.phase == 'volume':
        assert f.sized == ['selection', 'writer']
    parent = f.db.get_task(f.parent)
    parked = f.ending == 'escalate'
    if hasattr(f, 'challenges'):
        middle = ['prepare'] if f.variant in ('inherit', 'retry-blocked', *CARRIER_RANGES, *TERMINAL_CASES) else []
        expected = ['debit'] if f.variant == 'sole-match' and f.loss in LIVE_RELEASE else ['selection', *middle, 'claim']
        assert f.challenges == expected, f.challenges
    assert not f.actions and parent.status.value == ('escalated' if parked else 'completed')
    assert parent.block_kind is None and (parent.completed_at is None) == parked
    if parked:
        assert parent.note == 'authority_v2_refusal:policy_no_continue'
    assert parent.orchestration_step_count == f.step + 1
    assert f.entries[-1][1] == f.parent and f.entries[-1][2] != f.previous
    events = f.db.get_audit_logs(f.parent)
    if f.loss in JOIN_RELEASE:
        with closing(_reader(f)) as peer:
            history = [json.loads(raw) for raw, in peer.execute("SELECT payload FROM audit_log WHERE task_id=? "
                       "AND action='task_native_launch_boundary' ORDER BY id DESC LIMIT 2", (f.parent,))]
        reset, last = history
        assert set(reset) == {'kind', 'logical_owner', 'attempt_id', 'invocation_id', 'session_id', 'count'}
        assert reset['kind'] == 'started' and reset['count'] == 0 and reset['session_id'] == parent.current_session_id
        assert reset['logical_owner'] == last['logical_owner'] and last['kind'] == 'refused'
        one = f.loss in ('join-sweep', 'join-pending', 'join-taken') and f.variant != 'paid-replacement'
        assert last['count'] == (1 if one else 2)
        assert all(reset[k] != last[k] for k in ('attempt_id', 'invocation_id', 'session_id'))
        print('JOIN fresh start resets prior streak', f.mode, last['count'], flush=True)
    starts = [row['payload'] for row in events if row['action'] == 'session_start']
    assert len(starts) == sum(row['action'] == 'session_end' for row in events) == f.step + 1
    assert all(row['invocation_purpose'] == 'manager_decision' for row in starts)
    assert sum(row['session_id'] == f.entries[-1][2] for row in starts) == 1
    assert sum(row['action'] == 'orchestration_step' and row['payload']['step_number'] == f.step + 1
               for row in events) == 1
    workflow = int(f.phase != 'ordinary')
    counts = tuple(f.conn.execute('SELECT count(*) FROM ' + table).fetchone()[0] for table in (
        'workflow_seq_runs', 'workflow_seq_visits', 'task_results', 'workflow_seq_consumed_notifications'))
    if f.variant in PAIRED_BOOT:
        assert counts == (34, 40, 32 * 3 + 18 + len(f.takes), 34), counts
        assert all(f.baseline[k] == _watermark(f)[k] for k in ('runs', 'visits', 'inbox', 'spent'))
    elif f.background:
        n = f.background
        assert counts == (workflow+n, 4*workflow+n, (9 if workflow else 3)+3*n, workflow+n), counts
        assert f.baseline['runs'] == _watermark(f)['runs']
        assert f.baseline['visits'] == _watermark(f)['visits']
    elif f.phase == 'mail':
        assert counts == (3, 12, 20, 3), counts
    elif f.mode == 'unlaunched':
        assert counts == (0, 0, f.step + 1, 0), counts
    elif f.phase == 'collision' and f.scenario.startswith('next-'):
        assert f.step == 4 and len(set(f.children)) == 2
        assert counts == (1, 4, 11, 1), counts
    elif f.scenario == 'later':
        assert f.step == 5 and len(set(f.children)) == 2 and counts == (1, 4, 12, 1), counts
    elif f.prior:
        # Four visits, five manager POSTs, direct worker or pipeline
        # results, plus the distinct feedback row on a rolled-back advance.
        earlier = 1 if f.prior in PRIOR_WORKERS else 2 if f.prior == 'absent' else 4
        earlier += {'marked-feedback': 4, 'late-feedback': 1, 'two-clears': 4, 'middle-child': 6, 'middle-wait': 7}.get(f.prior, 0)
        earlier += PRIOR_WAITS.get(f.prior, 0) + int(f.prior in PRIOR_SAVED)
        current = int(f.scenario == 'plain') + 2 * int(f.variant in DIRECT_ARCHIVE)
        repeat = int(f.prior in PRIOR_REPEAT)
        assert f.step == 4 + repeat and counts == (1, 4, 9 + earlier + current + 2 * repeat, 1), counts
    elif f.variant == 'plain-prior-stop':
        assert f.step == 4 and counts == (1, 4, 10, 1), counts
    elif f.variant in TERMINAL_CASES:
        # Start, four visits, wait, delegate, done. Count real sibling and
        # trigger results separately from the empty-SID feedback.
        extra = int(f.variant not in DIRECT_TERMINALS) + int(f.variant.endswith('-later'))
        extra += int(f.variant in (*DIRECT_ARCHIVE, *CARRIER_ARCHIVE, *ADMISSION_FAILURES))
        extra += int(f.variant in DIRECT_ARCHIVE) + int(f.variant in SOLE_RESULTS)
        extra += int(f.variant in HISTORY) + int(f.variant == 'direct-archive-history')
        extra += 3 * int(f.variant in ('prior-carrier-later', 'sole-prior-carrier'))
        if f.variant in MANAGER_FAILURES:
            extra += 2 * (f.variant != 'manager-first-rc') + int(f.variant not in NO_POST)
        assert counts == (1, 4, 8 + extra, 1), counts
    elif f.scenario in ('recovered-then', 'recovered-final', *RECOVERED_FANOUT):
        extra = 2 * (f.variant == 'manager-child') + int(f.variant in PIPELINES[1:]) + int(f.variant == 'pipeline-sparse')
        extra += int(f.variant == 'superseded') - int(f.variant == 'cancelled')
        assert counts == (1, 4, 10 + extra, 1), counts
    elif f.scenario == 'nested':
        assert counts == (1, 4, 11, 1), counts
    elif f.scenario in ('executor-child', 'refused-child', RIVAL, HISTORICAL, *PAUSED_REFUSALS, *PRECLAIM, 'preclaim-held'):
        assert counts == (1, 4, 8, 1), counts
    elif f.scenario == 'retry-child':
        assert f.step == 6 and counts == (1, 4, 15, 1), counts
    elif f.scenario == 'lineage-child':
        assert f.step == 4 and counts == (1, 4, 11, 1), counts
        assert f.db.get_task(f.children[0]).revisit_of_task_id == f.remote
        assert all(f.db.get_task(key).status == 'failed' for key in (f.remote, f.too_far))
    else:
        assert counts == (workflow, 4 * workflow, f.step + 2 + 4 * workflow, workflow), counts
    _, _, sid, result_id = f.entries[-1]
    assert parent.current_session_id == sid
    print('APPLIED', f.mode, f.parent, f.step, f.step + 1, f.previous, sid, counts, flush=True)
    if f.prior in PRIOR_FEEDBACK:
        # D completed, including worker retirement. The independent 65-row
        # root cleanup refusal below must retain exactly this journal and move.
        final = _feedback_worker(f, sid)
        assert final.released is None and final.invocation.identity in f.org.orchestrator._team_moves._reservations
        assert not parked and workflow and hasattr(f, 'commits')
        assert len(f.atomic_turns) == f.step - 2
        assert f.atomic_turns[-2:] == [(f.step, f.previous), (f.step + 1, sid)]
        assert f.puts.count(f.parent) == f.takes.count(f.parent) == f.step + 1
        if f.prior in (*PRIOR_REPEAT, 'middle-wait', 'retry-proposal'):
            with closing(_reader(f)) as peer:
                steps, results = _step_records(peer, f.parent)
                applied = [(r[2]['step_number'], r[2]['decision']['action']) for r in steps
                           if r[2]['step_number'] >= 3]
                assert applied == [(3, 'fanout'), *((n, 'delegate') for n in range(4, f.step + 1)),
                                   (f.step + 1, 'done')]
                assert steps[-1][2]['decision']['summary'] == 'Ordinary work complete'
                assert f.atomic_turns == [(n, row[2]) for n, row in enumerate(results[3:], 4)]
                assert [r[2] for r in results] == [s for k, a, s in f.inputs if k == f.parent and a == MANAGER]
                # Start and wait publish via the continuation before the ordinary consumer.
                assert [(r[2], r[0]) for r in results] == [(s, pid) for _, k, s, pid in f.entries if k == f.parent]
                receipts = peer.execute('SELECT initiator_task_id,principal,session_id,result_id '
                                        'FROM workflow_seq_consumption_receipts ORDER BY result_id').fetchall()
                assert receipts == [(f.parent, MANAGER, r[2], r[0]) for r in results[:2]]
                consumed = [c.kwargs['result_row_id'] for c in f.consume.call_args_list if c.args[1] == f.parent]
                assert consumed == [r[0] for r in results[2:]]
                if f.prior == 'retry-proposal':
                    saved, = [r for _, k, _, r in f.entries if k == f.target]
                    assert not any(c.args[1] == f.target or c.kwargs['result_row_id'] == saved
                                   for c in f.consume.call_args_list)
                    assert _step_records(peer, f.target)[0] == [] and not f.db.get_children(f.target)
                print('HISTORY parent consumption', f.mode, [r[3] for r in receipts], consumed, flush=True)
                assert len(results) == len(set(r[2] for r in results)) == f.step + 1
                assert not f.background
                assert peer.execute('SELECT count(*) FROM tasks').fetchone() == (14 if f.prior == 'middle-wait' else 12,)
                assert counts[2] == (20 if f.prior == 'middle-wait' else 14 if f.prior == 'retry-proposal' else 15) + int(
                    f.scenario == 'plain')
                assert len(f.deliveries) == int(f.prior in PRIOR_REPEAT) + int(f.scenario == 'plain')
    if not hasattr(f, 'commits'):
        await _drained(f)
        return
    assert len([call for call in f.consume.call_args_list if call.args[1] == f.parent
                and call.kwargs['result_row_id'] == result_id]) == 1
    step, = [r for r in events if r['action'] == 'orchestration_step' and r['payload']['step_number'] == f.step + 1]
    assert step['payload']['decision']['action'] == f.ending
    if getattr(f, 'drift', None) == 'after-capture':
        assert f.restored_label['version'] == 3
    if f.variant in DIRECT_ARCHIVE:
        from runtime.orchestrator.task_prompt_headers import _build_prior_steps_from_db
        assert not any(row.action == 'feedback' for row in _build_prior_steps_from_db(f.org.orchestrator, f.parent))
    begin, = [r for r in events if r['action'] == 'session_start' and r['payload']['session_id'] == sid]
    end, = [r for r in events if r['action'] == 'session_end' and r['id'] > begin['id']]
    assert begin['agent'] == end['agent'] == MANAGER and 'session_id' not in end['payload']
    if f.scenario == 'legacy' or f.variant in LEGACY_FAILURES:
        assert not parked and not f.db.get_authority_policy_v2_attempt_for_result(result_id)
    elif f.scenario == 'peer-malformed-reverse':
        # The winner committed before the peer. Duplicate members veto even
        # an unrelated later result on replay. Isolate only the offending
        # cell to authenticate the new callback, then roll that control back.
        identity = dict(result_id=result_id, task_id=f.parent, agent=MANAGER)
        assert authenticated_omitted_result(f.db, **identity) is None
        with f.db._lock:
            assert not f.conn.in_transaction
            f.conn.execute('SAVEPOINT original_peer').close()
            try:
                with closing(f.conn.execute('UPDATE audit_log SET payload=? WHERE id=? AND payload=?',
                        ('{"result_id":-71}', f.covered, b'{"result_id":-71,"result_id":-71}'))) as cur:
                    assert cur.rowcount == 1
                assert authenticated_omitted_result(f.db, **identity)['session_id'] == sid
            finally:
                f.conn.execute('ROLLBACK TO original_peer').close()
                f.conn.execute('RELEASE original_peer').close()
        assert authenticated_omitted_result(f.db, **identity) is None
        print('LATE malformed replay refused, original winner authenticated in rollback control', flush=True)
    elif not parked:
        assert authenticated_omitted_result(f.db, result_id=result_id, task_id=f.parent, agent=MANAGER)
    if f.scenario == 'nested':
        _settled(f, sid)
        assert [item[1] for item in f.queue._queue._queue] == [f.outer]
        await _advance(f, 'join')
        assert f.db.get_task(f.outer).status == 'completed'
        assert len([r for r in f.db.get_audit_logs(f.outer) if r['action'] == 'fanout_join']) == 1
        await _drained(f)
        print('NESTED joined once', f.outer, f.parent, f.sibling, flush=True)
    elif workflow and not parked:
        await _retained_done(f, sid)
    else:
        await _drained(f)
        if parked:
            _escalated(f, sid, result_id)
        else:
            assert not f.snapshots
            _settled(f, sid)
    watermark = _watermark(f)
    extra = int(f.phase == 'collision' and f.scenario.startswith('next-') or f.scenario in ('retry-child', 'later'))
    if f.scenario in ('recovered-then', 'recovered-final', *RECOVERED_FANOUT):
        extra += 1
    if f.prior:
        extra += len(f.members)
        if f.prior in PRIOR_DISPLAY:
            extra += 2 + int(f.prior in ('manager-first', 'subscribe-first', 'release-first', 'late-feedback',
                                          'aliases-current'))
            extra += int(f.prior in PRIOR_REPEAT) + int(f.prior in PRIOR_EXTERNAL) + {'retry-earlier': 2, 'two-clears': 2,
                                                      'middle-child': 3, 'middle-wait': 3}.get(f.prior, 0)
    elif f.variant in TERMINAL_CASES:
        extra += int(f.variant in CARRIER_FAILURES or f.variant in MANAGER_FAILURES and f.variant != 'manager-first-rc')
        extra += int(f.variant.endswith('-later')) + int(f.variant in (*HISTORY, 'carrier-validation'))
        extra += 3 * int(f.variant in ('prior-carrier-later', 'sole-prior-carrier'))
        extra += 2 * int(f.variant == 'legacy-joint')  # manager sibling and passive carrier's first leg
    elif f.variant == 'plain-prior-stop':
        extra += 1
    elif f.variant in INNER_MEMBERS:
        extra += 1 + int(f.variant in PIPELINES[1:]) + int(f.variant == 'pipeline-sparse')
    if f.variant == 'superseded':
        extra += 2  # delegated worker and successor root
    if f.scenario == 'nested':
        extra += 2
    if f.scenario == 'lineage-child' or f.variant in RETRY_SELECTIONS or f.variant == 'retry-blocked':
        extra += 22  # twenty earlier roots and two failed workers
    if f.phase == 'mail':
        extra += 10
        workflow += 2
    per_history = 4 if f.scale is None else 3  # Page cases also seed one held root each.
    if f.variant in PAIRED_BOOT:
        assert len(watermark['tasks']) == 32 * per_history + 16
        assert watermark['inbox'] == watermark['spent'] and len(watermark['inbox']) == 34
        assert f.takes == f.targets[:len(f.entries)] and f.puts == f.targets
        assert len(f.inputs) == len(f.claims) == len(f.commits) == len(f.entries)
        return  # No periodic help between the two takes, or before idle reopen.
    assert len(watermark['tasks']) == (7 if workflow else 2) + per_history * f.background + extra
    assert watermark['inbox'] == watermark['spent'] and len(watermark['inbox']) == workflow + f.background
    await _periodic(f)
    assert watermark == _watermark(f) and f.puts == f.takes
    _idle(f)
    if f.scale is not None:
        f.clock.append(('drained', f.parent, time.monotonic_ns()))
        for name in ('start_audit', 'committed', 'commit', 'executor', 'report', 'release'):
            assert sum(kind == name and key == f.parent for kind, key, _ in f.clock) == 1, (name, f.clock)
        stamps = {kind: at for kind, key, at in f.clock if key == f.parent}
        assert stamps['put'] <= stamps['permit'] <= stamps['take'] <= stamps['start_audit']
        assert stamps['start_audit'] <= stamps['committed'] <= stamps['commit'] <= stamps['executor']
        assert stamps['executor'] <= stamps['report'] <= stamps['release'] <= stamps['drained']
        if f.phase != 'boot':
            worker = {kind: at for kind, key, at in f.clock if key == f.children[0]}
            assert worker['report'] <= worker['terminal'] <= worker['release'] <= stamps['permit']
    if hasattr(f, 'stage_reads'):
        _check_stage_queries(f)
    print('ONE', f.mode, sid, counts, f.clock, flush=True)


def _wait_storage(f: Any) -> tuple:
    """Bind both processes to the exact wait, including facts outside the general watermark."""
    with closing(_reader(f)) as peer:
        peer.execute('BEGIN')
        with closing(peer.execute('SELECT * FROM tasks WHERE id=?', (f.sibling,))) as cursor:
            row, = cursor.fetchall()
            task = dict(zip((col[0] for col in cursor.description), row, strict=True))
        events = peer.execute('SELECT * FROM audit_log WHERE task_id=? ORDER BY id', (f.sibling,)).fetchall()
        image = [peer.execute(sql, (f.sibling,)).fetchall() for sql in (
            'SELECT * FROM task_results WHERE task_id=? ORDER BY id',
            'SELECT * FROM jobs WHERE task_id=? ORDER BY id',
            'SELECT * FROM authority_policy_v2_session_bindings WHERE root_task_id=? ORDER BY binding_id',
            'SELECT * FROM authority_policy_v2_attempts WHERE root_task_id=? ORDER BY result_id')]
        image.append(peer.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND action='fanout_join'",
                                  (f.parent,)).fetchall())
    return task, events, image


def _wait_image(f: Any) -> str:
    return hashlib.sha256(repr(_wait_storage(f)).encode()).hexdigest()


async def _close_wait(f: Any, checkpoint: Path) -> None:
    assert f.prior == 'wait-again' and f.variant == 'sole-stop'
    if f.phase == 'old-join':
        # H spends the generic take without a claim. No wake crosses the boundary.
        await _without_callback(f, f.parent)
        _no_entry(f, *f.before_original)
        assert f.actions == ['done'] and f.atomic_turns == [(4, f.previous)]
    elif f.phase == 'job-loss':
        before = _watermark(f), _attempts(f)
        parked, events, evidence = _wait_storage(f)
        f.wait_snapshots = [f.db.get_task(f.sibling)]
        write = f.db.update_task_uncommitted
        ticks = []

        def heartbeat(key: str, **fields: Any) -> None:
            write(key, **fields)
            if key == f.sibling and 'last_heartbeat' in fields:
                assert f.db._lock._is_owned() and set(fields) == {'last_heartbeat'}
                tick, updated = f.conn.execute('SELECT last_heartbeat,updated_at FROM tasks WHERE id=?',
                                               (key,)).fetchone()
                assert tick == fields['last_heartbeat'] and tick != parked['last_heartbeat']
                parked.update(last_heartbeat=tick, updated_at=updated)
                f.wait_snapshots.append(f.wait_snapshots[-1].model_copy(update=dict(
                    last_heartbeat=datetime.fromisoformat(tick), updated_at=datetime.fromisoformat(updated))))
                assert f.db.get_task(key) == f.wait_snapshots[-1]
                ticks.append(tick)

        # The real queue tick can commit on either side of the losing writer.
        with patch.object(f.db, 'update_task_uncommitted', heartbeat):
            await _without_callback(f, f.sibling)
        _no_entry(f, *before)
        owner = f.job_loser
        assert owner.prepare_complete and owner.commit_entered and not owner.attempt_committed
        assert not owner.admitted and not owner.launch_observed and not f.conn.in_transaction
        current, audits, after = _wait_storage(f)
        assert ticks and current == parked, [k for k in parked if current[k] != parked[k]]
        assert evidence == after and f.db.get_job_status('JOB-201') == 'completed'
        assert audits[:len(events)] == events
        # Preparation telemetry commits outside the business writer. Only
        # this invocation's four observations and their seals can be new.
        added = audits[len(events):]
        assert all(row[1:3] == (f.sibling, MANAGER) for row in added)
        assert [row[3] for row in added] == [
            action for phase in ('intent', 'identity', 'expectation', 'terminal')
            for action in ('memory_runtime_' + phase, 'memory_collection_seal')]
        observations = [json.loads(row[4]) for row in added[::2]]
        assert len({(p['boot_id'], p['ordinal']) for p in observations}) == 1
        assert [p['session_id'] for p in observations] == [None] + [owner.session_id] * 3
        assert not observations[-1]['binding_known'] and observations[-1]['launched_callbacks'] == 0
        assert not f.queue._queue.qsize() and f.puts == f.takes
        print('HISTORY child entered DB, running job refused, park intact', _wait_image(f), len(ticks), flush=True)
        return
    else:
        assert f.phase == 'park-b' and f.db.get_job_status('JOB-201') == 'running'
        assert f.parked_steps == [1, 2] and f.actions == ['delegate', 'done']
        for _, key, sid, _ in f.entries:
            _settled(f, sid)
            if key in (*f.pipeline_legs, f.sibling):
                _feedback_released(f, sid)
    _idle(f)
    assert not f.queue._pending_counts and f.puts == f.takes and not f.queue._queue.qsize()
    assert not f.errors and not f.deliveries and not _watermark(f)['journal']
    closed = [c.kwargs['result_row_id'] for c in f.consume.call_args_list if c.args[1] == f.sibling]
    assert closed == [row for _, key, _, row in f.entries if key == f.sibling]
    # Keep only observations. No task, handle, owner or queue item is restored.
    evidence = dict(origin=f.phase, sibling=f.sibling, image=_wait_image(f), results=closed,
                    entries=f.entries, inputs=f.inputs, puts=f.puts, takes=f.takes,
                    legs=f.pipeline_legs, requests=f.wait_posts, parks=f.parked_steps)
    checkpoint.with_name('wait.json').write_text(json.dumps(evidence))
    checkpoint.write_text(json.dumps((f.parent, f.step, f.previous, None, f.db_path.stat().st_ino, _watermark(f))))
    print('HISTORY closed', f.phase, f.db_path.stat().st_ino, evidence['image'], closed, flush=True)


def _read_old_join(f: Any) -> None:
    from runtime.orchestrator.ordinary_return import _Dispatch
    from runtime.orchestrator.task_pause import TaskInvocation, eligible

    orch = f.org.orchestrator
    verify = _Dispatch.feedback_wait
    display = _Dispatch.feedback_display
    reads, losses = [], []

    def observed(proof: Any, *args: Any) -> tuple:
        result = verify(proof, *args)
        assert proof.db is f.db and proof.budget.accepted_rows and proof.budget.traversed
        reads.append((result[1], result[-1][0][0]))
        return result

    def displayed(proof: Any, *args: Any) -> tuple:
        try:
            return display(proof, *args)
        except ValueError as exc:
            losses.append(getattr(exc, 'code', str(exc)))
            raise

    expected = [(row, job) for row, job in zip(f.closed_waits[:2], ('JOB-101', 'JOB-201'), strict=True)]
    ids = _resume_payload(f, 2)['blocking_job_ids']
    original = json.dumps(ids)
    earlier = json.dumps(_resume_payload(f, 1)['blocking_job_ids'])
    compact = json.dumps(ids, separators=(',', ':'))
    assert len({original, earlier, compact}) == 3
    with patch.object(_Dispatch, 'feedback_wait', observed), patch.object(_Dispatch, 'feedback_display', displayed):
        previous = original
        for retained in (original, earlier, original, compact, original):
            if retained != previous:
                with closing(sqlite3.connect(f.db_path, timeout=0)) as peer, peer:
                    assert peer.execute('UPDATE tasks SET blocked_on_job_ids=? WHERE id=? AND blocked_on_job_ids=?',
                                        (retained, f.sibling, previous)).rowcount == 1
                previous = retained
            reads.clear()
            losses.clear()
            # No overlapping worker survived the old process. Use the same
            # read as a non-overlapping take, stopping before preparation.
            task = f.db.get_task(f.parent)
            owner = TaskInvocation(orch, task, MANAGER, orch._build_session_id())
            allowed = eligible(orch, task, invocation=owner)
            print('HISTORY retained', retained, allowed, reads, losses, flush=True)
            assert allowed == bool(owner.join_owner) == (retained == original)
            assert reads == expected and not owner.journal_entered
            if retained != original:
                assert losses == ['ordinary_feedback_wait']
            else:
                assert not losses and not owner.join_owner[2]
    assert f.baseline == _watermark(f) and not f.inputs and not f.puts and not f.claims
    print('HISTORY retained B verified, A substituted and refused, B restored', reads, flush=True)


async def _resume_wait(shell: dict, f: Any, checkpoint: Path) -> None:
    evidence = json.loads(checkpoint.with_name('wait.json').read_text())
    f.sibling, f.wait_posts = evidence['sibling'], evidence['requests']
    f.closed_waits = evidence['results']
    assert _wait_image(f) == evidence['image'] and not f.inputs and not f.puts and not f.takes
    assert not f.queue._queue.qsize() and not f.queue._pending_counts
    if f.phase == 'read-join':
        assert evidence['origin'] == 'old-join' and f.step == 4
        _read_old_join(f)
        assert _wait_image(f) == evidence['image']
        return
    assert evidence['origin'] == 'park-b' and f.phase == 'resume-b' and f.step == 3
    f.parked_steps, f.pipeline_legs = evidence['parks'], evidence['legs']
    f.bound_posts, f.triggers, f.clear_ids = [], [], []
    f.actions.insert(0, 'delegate')
    f.entries.extend(map(tuple, evidence['entries']))
    f.inputs.extend(map(tuple, evidence['inputs']))
    f.puts.extend(evidence['puts'])
    f.takes.extend(evidence['takes'])
    f.closed_sessions = {sid for _, _, sid, _ in f.entries}
    f.carrier = f.db.get_task(f.pipeline_legs[0]).parent_task_id
    assert f.db.get_job_status('JOB-201') == 'running' and not f.claims and not f.commits
    await _prior_terminal(shell, f)
    assert f.parked_steps == [1, 2] and len(f.wait_posts) == 2
    assert [args for args in f.claims if args[0] == f.sibling and args[2] == 'blocked_on_job'] == [
        (f.sibling, 'in_progress', 'blocked_on_job', 3)]
    parent = f.db.get_task(f.parent)
    f.step, f.previous = parent.orchestration_step_count, parent.current_session_id
    await _terminal_chain(f, f.parent, f.children[0])
    _original_ready(f)
    await _finish(f)
    checkpoint.write_text(json.dumps((f.parent, f.step, f.previous, f.children[0],
                                      f.db_path.stat().st_ino, _watermark(f))))


async def _arm(shell: dict, phase: str, scratch: str) -> None:
    entered = time.monotonic_ns()
    mode = phase
    fields = phase.split(':') if ':' in phase else [phase, 'none', 'done']
    phase, loss, ending = fields[:3]
    scenario = fields[3] if len(fields) >= 4 else ''
    variant = fields[4] if len(fields) == 5 else ''
    variant, _, gate = variant.partition('@')
    variant, _, prior = variant.partition('+')
    assert not prior or prior in (*PRIOR_WORKERS, *PRIOR_DISPLAY)
    paired = variant in PAIRED_BOOT
    scale = int(scenario.split('-')[1]) if scenario.startswith(('scale-', 'time-')) else None
    assert scale in (None, 0, 4, 12, 61)
    validation_order = loss.removeprefix('validate-') if phase == 'boot' and loss.startswith('validate-') else ''
    if phase == 'boot' and loss in JOIN_BOOT:
        validation_order = loss
    deferred = phase == 'boot' and (bool(validation_order) or scenario in ('early', 'late', 'invalid', 'exhaust'))
    if variant.startswith('ordinary-wiring-'):
        deferred = False
    if mode in RECOVERY_CASES or mode == 'linked':
        phase = 'ordinary'
    shell['usage_failures'] = []
    home = Path(scratch).resolve()
    os.environ['HAPPYRANCH_DAEMON_HOME'] = str(home)
    for key in ('HAPPYRANCH_TASK_TMP_ROOT', 'HAPPYRANCH_TASK_SCRATCH_MANIFEST'):
        os.environ.pop(key, None)
    lock = acquire_daemon_lock(home)
    prepare_layout_references()
    background = None
    cross_wait = phase in ('old-join', 'read-join', 'park-b', 'resume-b')
    if scenario == HISTORICAL or cross_wait:
        # Both interpreters receive identical keeper and selector bytes. The
        # losing interpreter must see only its own production package.
        from runtime.orchestrator import launch_refusals, task_pause, ordinary_return
        roots = {Path(item).resolve() for item in sys.path if (Path(item) / 'runtime/__init__.py').is_file()}
        assert roots == {Path.cwd()}, roots
        modules = (launch_refusals, task_pause, run_step, ordinary_return, sequential_initiator, sys.modules[__name__])
        if cross_wait:
            from runtime.infrastructure.db import tasks
            modules += (tasks,)
        for module in modules:
            path = Path(module.__file__).resolve()
            assert path == Path.cwd() / (module.__name__.replace('.', '/') + '.py')
            print('SPENT input', phase, path, hashlib.sha256(path.read_bytes()).hexdigest(), flush=True)
    periodic_transfer = scenario == HISTORICAL and phase == 'periodic'
    resume_wait = phase in ('read-join', 'resume-b')
    restore = phase in ('boot', 'reopen', 'dynamic') or periodic_transfer or resume_wait
    if not restore:
        if scenario in ('source', 'control', 'tail') or paired:
            background = await asyncio.to_thread(_background_settings, shell)
        _initialize(shell, home, mode)
    else:
        assert lock.proof.proven
    cut = scenario.removeprefix('cut-') if scenario.startswith('cut-') else ''
    if cut in ('publish', 'displaced', 'returned', 'decision'):
        scenario = 'spent'
    record_daemon_pid(home)
    runtime = RuntimeDir.load(home / 'runtime')
    assert runtimes.load().active == runtime.root
    # Open the exact file before any startup owner can settle a pending task.
    # A pending child or replacement manager is deliberately not dispatched.
    writer_record = home / 'writer.json'
    if cut and phase == 'reopen':
        path = shell['OrgPaths'](runtime.orgs_dir / 'scratch').db_path
        inode, digest = json.loads(writer_record.read_text())
        assert path.stat().st_ino == inode
        image = _writer_image(SimpleNamespace(db_path=path))
        assert hashlib.sha256(repr(image).encode()).hexdigest() == digest
        print('REOPEN writer image', cut, digest, flush=True)
        return
    physical = None
    if phase == 'boot' and (scenario == 'physical' or scenario.startswith('physical-old-')):
        path = shell['OrgPaths'](runtime.orgs_dir / 'scratch').db_path
        physical = await asyncio.to_thread(_physical_seed, path, home / 'return.json', scenario)
    loop = asyncio.get_running_loop()
    with ExitStack() as stack:
        stack.enter_context(patch('runtime.platform.backend_factory.select_session_backend',
                                  return_value=MacOSProcessGroupBackend()))
        if phase == 'dynamic':
            assert scenario == 'attachment' and variant in ('withdraw', 'missing')
            await _dynamic_withdrawal(shell, runtime, home, variant == 'missing')
            return
        with ExitStack() as startup:
            names = None
            if loss in ('drop', 'fault') and scenario in ('early', 'late', 'invalid', 'exhaust'):
                names = _observe_names(startup, phase, shell['OrgPaths'](runtime.orgs_dir / 'scratch').db_path)
            cold = scenario in ('absent-names', 'broken-lookup')
            if cold:
                path = shell['OrgPaths'](runtime.orgs_dir / 'scratch').db_path
                with closing(_reader(SimpleNamespace(db_path=path))) as c:
                    assert not c.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'identity_name_*'").fetchall()
                effects = _observe_deferred_store(startup)
            interrupted = _interrupt_load(startup) if deferred or cold else []
            state = await asyncio.to_thread(DaemonState.from_runtime, runtime, shell['Settings'](),
                                            startup_lock_proof=lock.proof)
        queue = state.queue
        if phase == 'boot':
            # Wiring and late validation must own their production binding.
            assert queue._publication_loop is None
        else:
            queue.bind_loop(loop)
        startup_cleanup = AsyncExitStack()
        retained = None
        try:
            if cold:
                assert len(interrupted) == 1 and interrupted[0] > 0 and not queue._queue.qsize()
                with closing(_reader(SimpleNamespace(db_path=path))) as c:
                    assert not c.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'identity_name_*'").fetchall()
                    assert c.execute('SELECT version FROM ordinary_stage_ready').fetchall() == [(1,)]
                    present = c.execute("SELECT name FROM sqlite_schema WHERE name="
                                        "'ordinary_stage_agent_cell_task_json'").fetchall()
                    if scenario == 'broken-lookup':
                        assert effects == ['refused'] and not present and not state.orgs
                        assert state.broken_orgs == {'scratch': 'org_database_unavailable'}
                    else:
                        assert present and not state.orgs and state.broken_orgs == {'scratch': 'profile_consumer_changed'}
                        held = state._startup_held_orgs['scratch']
                        assert held._runner_admission_closed and held.db._coding_startup_validation.reason
                        assert held.naming_readiness == 'unavailable' and held.naming_diagnostic == 'naming_not_installed'
                        assert effects == ['installed', ('active', effects[1][1]), 'absent', ('unknown', effects[1][1])]
                print('NAMING deferred', scenario, effects, 'no namespace installed or work queued', flush=True)
                return
            if phase == 'reopen' and variant in COMPENSATED:
                assert not state.orgs and state.broken_orgs == {'scratch': 'profile_consumer_changed'}
                held = state._startup_held_orgs['scratch']
                assert held._runner_admission_closed and held._startup_publication_held
                assert str(held._startup_authority_error) == 'authority_pointer_not_ready'
                parent, _, _, _, inode, baseline = json.loads((home / 'return.json').read_text())
                path = shell['OrgPaths'](runtime.orgs_dir / 'scratch').db_path
                saved = SimpleNamespace(parent=parent, db_path=path)
                _compensated_writers(saved)
                assert path.stat().st_ino == inode and _watermark(saved) == baseline
                assert not queue.is_running() and not queue._queue.qsize() and not queue._pending_counts
                print('REOPEN compensated writer held, no replay', mode, flush=True)
                return
            assert not state.broken_orgs, state.broken_orgs
            if names is not None:
                assert names == {'lose': ['install', 'reserved', 'load'], 'boot': ['refresh', 'reserved'],
                                 'reopen': ['load']}[phase], names
                print('NAMING', mode, names, 'v2 exact owners and claims', flush=True)
            org = state.orgs['scratch']
            f = SimpleNamespace(state=state, org=org, root=org.root, db=org.db, conn=org.db._conn, queue=queue,
                db_path=shell['OrgPaths'](org.root).db_path, coordinator=state.profile_coordinator,
                auth={'x-happyranch-surface': 'cli', 'authorization': 'Bearer synthetic-setup-founder'},
                primary=shell['CODING'], catalog=shell['dr_catalog'](), phase=phase,
                mode=mode, provider_id='10000000-0000-4000-8000-000000000002',
                entries=[], snapshots=[], children=[], actions=[ending], loss=loss, ending=ending,
                scenario=scenario, variant=variant, validation_order=validation_order, scale=scale, background=0, cut=cut, cuts=[],
                observations=[], prior=prior, gate=gate)
            checkpoint = home / 'return.json'
            pair_file = home / 'paid-pair.json'
            f.peer = scenario.startswith('peer-') or scenario.startswith('dense-') and scenario.count('-') == 2
            f.veto = f.peer and scenario.endswith(('-select', '-stop'))
            if restore:
                f.parent, f.step, f.previous, child, inode, f.baseline = json.loads(checkpoint.read_text())
                if paired:
                    f.pair, journals = json.loads(pair_file.read_text())
                    f.targets = [p[0] for p in f.pair]
                    assert f.pair[0] == [f.parent, f.step, f.previous, child]
                    assert journals == [_watermark(SimpleNamespace(db_path=f.db_path, parent=key))['journal']
                                        for key in f.targets]
                    f.background = 33
                    if phase == 'boot':
                        _observe_pages(stack, f)
                if scenario == 'nested':
                    f.outer = f.db.get_task(f.parent).parent_task_id
                    f.sibling, = [key for key in f.db.get_children(f.outer) if key != f.parent]
                assert inode == f.db_path.stat().st_ino and f.baseline == _watermark(f)
                if resume_wait:
                    assert child is None and prior == 'wait-again' and variant == 'sole-stop'
                elif scenario in UNTAGGED_REFUSALS:
                    assert child is None and (phase == 'reopen' or phase == 'boot' and scenario in HELD_EVENTS)
                else:
                    f.children.append(child)
                if phase == 'boot' and scenario in RECOVERED_FANOUT:
                    f.members = json.loads(f.db.get_task(f.parent).active_fanout)['children_ids']
                    f.sibling, = [key for key in f.members if key != child]
                if scenario in ATTRIBUTE_CASES:
                    _attribute_history(f, child, cleared=True)
                if scale is not None:
                    f.background = scale
                if scenario in ('source', 'control', 'tail'):
                    f.background = 32
                    if phase == 'boot':
                        _observe_pages(stack, f)
            else:
                f.actions = (['start', 'wait'] if phase != 'ordinary' else []) + ['delegate', ending]
            if phase == 'ordinary' or scenario in ('recovered-child', *RECOVERED_JOINS, *PRECLAIM, *PRECLAIM_RACES) and phase not in ('boot', 'reopen'):
                shell['usage_register'](f)
            _instrument(stack, shell, f)
            if physical:
                f.physical = physical
                _observe_stage_queries(stack, f)
            if phase == 'boot':
                f.clock.append(('boot', f.parent, entered))
                f.recovery_start = _attempts(f)
            old_record = home / 'saturated.json'
            if scenario == HISTORICAL and restore:
                f.old_image = json.loads(old_record.read_text())
                assert lock.proof.proven and _saturated_image(f) == f.old_image
                assert not f.puts and not f.takes and not f.inputs and not queue._queue.qsize()
                if phase != 'reopen':
                    from runtime.orchestrator.prompt_loader import load_agent_with_revision
                    manager = load_agent_with_revision(org.orchestrator._paths, MANAGER)
                    assert manager
                    with f.db._lock:
                        _dispatch_checks(f, f.db.get_task(f.parent), manager)
                    assert not f.puts and _watermark(f) == f.baseline
            if periodic_transfer or resume_wait:
                # Same file, new attachment. No startup sweep or wiring discovery.
                from runtime.daemon.app import ensure_workers_started
                from runtime.daemon.coding_startup_validation import require_ready
                require_ready(f.db)
                org.bind_authority_v2_owner()
                assert f.db.get_authority_selector('engineering') is not None
                org.orchestrator.attach_thread_queue(org.thread_queue, loop, rediscover=False)
                ensure_workers_started(state)
                assert queue.is_running() and org.orchestrator._queue is queue
            elif phase in ('boot', 'reopen') and scenario in ('recovered-child', 'legacy-resume', *RECOVERED_JOINS):
                await startup_cleanup.enter_async_context(_join_startup(f, state, lock))
                if not paired and (scenario == 'recovered-child' and phase == 'boot'
                                   or validation_order in ('ready-first', 'race', *JOIN_BOOT)):
                    f.startup = startup_cleanup
                else:
                    await startup_cleanup.aclose()
            else:
                await asyncio.to_thread(_initialize_runnable_startup, state, lock_proof=lock.proof)
            assert state.orgs.get('scratch') is org and not state.broken_orgs
            state.host_cleanup_recovery.start()
            validation = getattr(f.db, '_coding_startup_validation', None)
            if phase == 'boot' and variant in BOOT_CALLBACKS:
                await _boot_withdrawal(f, validation, interrupted)
                return
            if periodic_transfer or resume_wait:
                assert not f.wake.called and not f.inputs and not f.puts and not f.claims
                assert not f.commits and not queue._queue.qsize() and _watermark(f) == f.baseline
            elif paired and phase == 'boot':
                await _paired_boot(f, validation, interrupted)
            elif deferred:
                await _validation_boot(f, state, validation, interrupted)
                if validation_order in VALIDATION_LOSERS or scenario in ('invalid', 'exhaust'):
                    return
            else:
                if validation is not None:
                    validation.start(state, org)
                await _boot_services(f, state, validation)
            _layout(shell, f.db, mode)
            if physical:
                await _physical_delivery(f)
            if phase == 'reopen':
                assert not f.inputs and not f.puts and not f.takes
                assert f.baseline == _watermark(f)
                _idle(f)
                if (scenario in UNTAGGED_REFUSALS and scenario.endswith(('-prepared', '-mixed'))
                        or loss in ('join-prepared', 'join-mixed')):
                    entry, = f.baseline['journal']
                    assert entry['task_id'] == f.parent and entry['phase'] == 'unknown'
                    assert f.db.get_task(f.parent).status == 'failed'
                if loss == 'join-unknown':
                    await _unknown_join(f)
                if scenario == 'preclaim-unknown':
                    original, = f.baseline['journal']
                    assert original['phase'] == 'unknown' and original['context']['producer_settled']
                    assert original['task_id'] == child and f.db.get_task(f.parent).current_session_id == f.previous
                    await _periodic(f)
                    assert not f.inputs and not f.puts and f.baseline == _watermark(f)
                if scenario.startswith('dense-'):
                    with closing(_reader(f)) as reader:
                        _persistent_volume(reader, f, 'idle reopen')
                if f.veto:
                    await _stage_veto(f)
                elif f.peer:
                    _peer_oracle(f)
                print('REOPEN no replay', mode, 'retained', len(f.baseline['journal']), flush=True)
                return
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),
                                         base_url='http://private', trust_env=False) as f.client:
                if mode == 'linked':
                    await _linked(shell, f)
                    assert not shell['usage_failures'], shell['usage_failures']
                    return
                if resume_wait:
                    await _resume_wait(shell, f, checkpoint)
                    assert not f.errors and not shell['usage_failures']
                    return
                if not restore:
                    if phase in ('old-join', 'park-b', 'job-loss'):
                        await _prefix(shell, f)
                        await _close_wait(f, checkpoint)
                        assert not f.errors and not shell['usage_failures']
                        return
                    if scenario == JOIN_EVENT:
                        await _spent_join_witness(shell, f)
                    if variant == 'direct-refused' and loss == 'join-readback':
                        try:
                            await _prefix(shell, f)
                        finally:
                            retained = getattr(f, 'retained_failure', None)
                        assert retained is not None and not f.errors and not shell['usage_failures']
                        assert all(handle.poll() is not None for handle in f.handles.values())
                        return
                    if f.gate:
                        try:
                            async with _custody_cut(f):
                                await _prefix(shell, f)
                                await _finish(f)
                        finally:
                            retained = getattr(f, 'retained_failure', None)
                        assert not f.errors and not shell['usage_failures']
                        checkpoint.write_text(json.dumps((f.parent, f.step, f.previous, f.children[0],
                                                           f.db_path.stat().st_ino, _watermark(f))))
                        return
                    await _prefix(shell, f)
                    if paired:
                        await _finish(f)
                        f.pair = [(f.parent, f.step, f.previous, f.children[0])]
                        assert f.actions == ['done'] and not f.errors and not f.launches
                        f.scenario, f.children = 'recovered-last', []
                        f.actions = ['start', 'wait', 'delegate', 'done']
                        await _prefix(shell, f)
                        await _finish(f)
                        f.pair.append((f.parent, f.step, f.previous, f.children[0]))
                        assert f.actions == ['done'] and not f.errors and not f.launches
                        f.targets = [p[0] for p in f.pair]
                        f.background = 1
                        await _seed_pages(shell, f, background)
                        _observe_pages(stack, f)
                        assert not shell['usage_failures'] and not f.consumptions and not _unread(f)
                        assert all(proc.poll() is not None for proc in f.handles.values())
                        _pair_checkpoint(f, checkpoint, pair_file)
                        return
                    if variant in LOST_RETIREMENT:
                        retained = f.retained_failure
                        assert not shell['usage_failures'] and not f.errors
                        assert all(proc.poll() is not None for proc in f.handles.values())
                        return
                    assert not shell['usage_failures'], shell['usage_failures']
                    if cut:
                        if cut == 'admit':
                            await _finish(f)
                            assert f.cuts == ['admitted'] and f.db._v2_live_attempt_owners == f.prior_owners
                            assert _new_stages(f) == ['admitted', 'claim_audited', 'evaluation_audited',
                                                      'consumed_audited', 'refused']
                        elif cut in ('claim', 'refusal', 'replaced', 'winner'):
                            with ExitStack() as attempt:
                                _attempt_cut(attempt, f)
                                await _advance(f, 'escalate')
                            await _attempt_result(f)
                        assert not f.errors
                        _idle(f)
                        assert all(handle.poll() is not None for handle in f.handles.values())
                        digest = hashlib.sha256(repr(_writer_image(f)).encode()).hexdigest()
                        writer_record.write_text(json.dumps((f.db_path.stat().st_ino, digest)))
                        print('WRITER', cut, digest, flush=True)
                        return
                    if background is not None:
                        await _seed_pages(shell, f, background)
                        _observe_pages(stack, f)
                if paired:
                    assert phase == 'boot' and not f.inputs and not f.takes
                    for f.parent, f.step, f.previous, child in f.pair:
                        f.children, f.actions = [child], ['done']
                        if f.parent == f.targets[1]:
                            f.scenario = 'recovered-last'
                            f.members = json.loads(f.db.get_task(f.parent).active_fanout)['children_ids']
                            _fanout_parked(f)
                        await _finish(f)
                    assert f.takes == f.targets and not f.deliveries and not f.errors
                    assert not shell['usage_failures'] and not f.consumptions
                    _pair_checkpoint(f, checkpoint, pair_file)
                    return
                if f.peer:
                    if phase == 'periodic':
                        f.peer_commit = len(f.stage_reads)
                        await asyncio.to_thread(_peer_stage, f)
                        assert len(f.stage_reads) == f.peer_commit
                    else:
                        _late_writer(stack, f)
                if scenario == 'dense-7417' and phase == 'periodic':
                    await asyncio.to_thread(_stage_volume, f)
                if phase == 'volume':
                    await asyncio.to_thread(_stage_volume, f)
                    await asyncio.to_thread(_volume_samples, f)
                    if f.loss == 'drop':
                        f.recovery_start = _attempts(f)
                        await _periodic(f)
                        assert f.discovery and f.queue._queue.qsize() == 1
                        assert not f.queue._admission_reservations
                if phase in ('periodic', 'lose') or scale is not None and phase != 'boot':
                    f.baseline = _watermark(f)
                if phase == 'lose':
                    print('LOSS clock', f.mode, f.clock, flush=True)
                if phase == 'periodic' and not f.veto:
                    if periodic_transfer:
                        assert not f.wake.called and not f.puts and not f.takes and not f.inputs
                        print('SPENT periodic only, no earlier publication', flush=True)
                    f.wake.reset_mock()
                    f.examinations.clear()
                    f.wake_reads.clear()
                    f.clock.append(('sweep', f.parent, time.monotonic_ns()))
                    f.recovery_start = _attempts(f)
                    if scenario == 'spent':
                        await _cancel_publication(f)
                    if scenario in ('source', 'control'):
                        await _one_publisher(f)
                    else:
                        await _periodic(f)
                try:
                    if f.veto:
                        await _stage_veto(f)
                    elif scenario in LOST_CHAIN:
                        _cancellation_won(f)
                    elif scenario == 'preclaim-unknown':
                        before = _watermark(f)
                        await _periodic(f)
                        assert before == _watermark(f) and f.puts == f.takes
                        assert not f.queue._queue.qsize() and not f.deliveries
                        _idle(f)
                        print('PRECLAIM retained original UNKNOWN, periodic veto', flush=True)
                    elif phase != 'lose':
                        if phase == 'boot' and scenario in RECOVERED_JOINS and loss not in JOIN_BOOT:
                            if scenario in RECOVERED_THEN:
                                await _recovered_then(shell, f, f.children[0])
                            else:
                                _joined_siblings(f)
                        try:
                            await _finish(f)
                            if hasattr(f, 'retry_reads'):
                                if f.variant in ('prior-retry', 'retry-stop'):
                                    assert f.retry_before[f.parent, WORKER] == [f.older]
                                    assert f.retry_reads and set(f.retry_reads) == {(f.parent, WORKER)}
                                    assert f.prior_reads and set(f.prior_reads) == {(f.parent, WORKER)}
                                else:
                                    target = WORKER if f.variant == 'retry-blocked' else 's3_alt'
                                    assert (f.parent, target) in f.retry_reads and (f.parent,) in f.retry_reads
                                if f.loss == 'join-capacity':
                                    assert f.challenges == ['debit', 'failure']
                                print('RETRY populations', f.mode, f.retry_before, len(f.retry_reads), flush=True)
                        finally:
                            if f.loss.startswith('join-'):
                                retained = getattr(f, 'retained_failure', None)
                        if scenario == HISTORICAL:
                            assert _saturated_image(f) == f.old_image
                        if f.peer:
                            assert len(f.late) == 1 and f.late[0].admitted
                            _peer_oracle(f)
                finally:
                    if scale is not None:
                        print('CLOCK', f.mode, f.parent, f.children[0], json.dumps(f.clock), flush=True)
                        _scale_report(f)
                if scenario.startswith('dense-'):
                    with closing(_reader(f)) as reader:
                        _persistent_volume(reader, f, 'loss' if phase == 'lose' else 'retired')
                if scenario == HISTORICAL and phase == 'lose':
                    old_record.write_text(json.dumps(_saturated_image(f)))
                if scenario == 'unread-barrier' or loss == 'join-readback' or variant in FAILED_TAKES:
                    retained = f.retained_failure
                    assert all(handle.poll() is not None for handle in f.handles.values())
                    return
                if variant in LOST_CALLBACK:
                    assert f.lost_runner.done() and not f.errors and not shell['usage_failures']
                    assert all(handle.poll() is not None for handle in f.handles.values())
                    return
                if hasattr(f, 'commits'):
                    checkpoint.write_text(json.dumps((f.parent, f.step, f.previous,
                                                       None if scenario in UNTAGGED_REFUSALS else f.children[0],
                                                       f.db_path.stat().st_ino, _watermark(f))))
                if mode in RECOVERY_CASES:
                    assert f.puts.count(f.parent) == f.takes.count(f.parent) == 2
                    assert len(f.entries) == 2 + int(mode in ('resume', 'pause'))
                    before = (list(f.launches), list(f.entries), list(f.puts), list(f.takes), len(f.consumptions))
                    await discover_pause_work(org, queue)
                    await _drained(f)
                    assert (f.launches, f.entries, f.puts, f.takes, len(f.consumptions)) == before
                    assert _child_snapshot(shell, f, f.children[0], 'replay') == f.committed
                    assert all(proc.poll() is not None for proc in f.processes)
                    shell['check_usage'](f, 'A7 terminal ' + mode)
                    assert not shell['usage_failures'], shell['usage_failures']
        finally:
            async def require_barrier(operation):
                try:
                    await operation()
                except RuntimeError as exc:
                    assert exc.args == ('native_task_drain_incomplete',)
                    assert retained in queue._native_work and retained in org._native_task_users
                    print('REFUSAL retained barrier', operation.__name__, flush=True)
                else:
                    raise AssertionError('failed owner disappeared')

            try:
                try:
                    await startup_cleanup.aclose()
                finally:
                    if retained is not None:
                        await require_barrier(queue.stop)
                    else:
                        await queue.stop(timeout=30)
                        queue.assert_native_idle()
            finally:
                try:
                    if retained is not None:
                        await require_barrier(state.close_all)
                    elif variant in (*LOST_CALLBACK, *BOOT_CALLBACKS) and hasattr(f, 'lost_runner'):
                        try:
                            await state.close_all()
                        except RuntimeError as exc:
                            assert exc.args == ('active_runners_in_flight',)
                            assert org._runner_tasks == {f.lost_runner}
                            assert org.db.get_task(f.parent).block_kind == 'delegated'
                            print('PAID retained close barrier', f.mode, flush=True)
                        else:
                            raise AssertionError('unconfirmed callback allowed state close')
                    else:
                        await state.close_all()
                finally:
                    state.metrics_store.close()
