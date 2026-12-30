"""Private, single-boot observations. Only the outer grader exports counts."""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import logging
import math
import os
import stat
from pathlib import Path
from types import SimpleNamespace


def successful(task):
    return task is not None and task.done() and not task.cancelled() and task.exception() is None


def target_matches(task, monitor, slug, root, code):
    coro = task.get_coro()
    if coro.cr_frame is None or coro.cr_code is not code:
        return None
    args = coro.cr_frame.f_locals
    return args['self'] is monitor and args['slug'] == slug and args['root'] == root


class Boot:
    """Use the startup tool's existing slot. Keep handles out of the wire format."""

    def __init__(self, startup):
        self.startup = startup
        self.members = {}
        self.invalid = self.shutdown_invalid = False
        self.state = self.monitor = self.handoff = self.lifespan = None
        self.events = []
        self.stop = []
        self.delivery = {}
        self.samples = []
        self.owners = {}
        self.jobs_idle = self.tasks_idle = self.helpers_idle = None
        self.builder_seen = False

    def functions(self):
        from runtime.daemon import app, jobs_runner
        from runtime.daemon.coding_startup_validation import CodingStartupValidation as Owner
        from runtime.daemon.org_integrity_monitor import OrgIntegrityMonitor as Monitor
        from runtime.daemon.org_state import OrgState
        from runtime.daemon.queue import TaskQueue, _AttachmentNotificationQueue
        from runtime.daemon.state import DaemonState
        from runtime.infrastructure.db.audit import AuditMixin
        from runtime.infrastructure.workflow_schema import _read_workflow_schema
        from runtime.infrastructure.workflow_schema_load import _LoadValidation, _complete_sequential
        from runtime.workflows.sequential_builtin import SequentialBuiltinStore
        from runtime.workflows.sequential_history import read_sequential_history
        from uvicorn.lifespan.on import LifespanOn

        self.app_code = inspect.unwrap(app._lifespan).__code__
        self.full_code = _complete_sequential.__code__
        self.jobs = jobs_runner
        self.attach_code = Monitor._light_attach.__code__
        return {
            DaemonState.from_runtime: 'discovery', inspect.unwrap(OrgState.load): 'attached',
            _read_workflow_schema: 'legacy', _LoadValidation.read_schema: 'light',
            Owner.validate: 'validate', Owner.finish: 'finish', Owner.run: 'run',
            read_sequential_history: 'history', SequentialBuiltinStore.ensure_registered: 'builtin',
            inspect.unwrap(AuditMixin.insert_audit_log): 'insert',
            _AttachmentNotificationQueue.join_puts: 'notifications',
            Monitor.launch_light_attach: 'handoff', logging.Logger.info: 'info',
            logging.StreamHandler.emit: 'emit', logging.Handler.handleError: 'handler_error',
            Monitor.close: 'close', TaskQueue.stop: 'queue',
            jobs_runner.terminate_all_inflight: 'jobs', DaemonState._drain_cleanup_diagnostics: 'diagnostics',
            DaemonState.close_all: 'closed', LifespanOn.send: 'ack', LifespanOn.shutdown: 'shutdown',
        }

    def observe(self, name, event, frame, value):
        local = frame.f_locals
        obj = local.get('self')
        returned = event == 'return'
        if name == 'discovery' and returned:
            self.discovered = local['roots']
            self.state = value
        elif name == 'load' and event == 'enter':
            slug = local['slug']
            if slug in self.members or self.state is not None:
                self.invalid = True
            self.members[slug] = SimpleNamespace(root=local['root'], owner=local['attachment_owner'],
                org=None, db=None, first=None, requests=0, bad_read=False, light=0, full=False,
                reads=[], completed=[], validated_in_time=False,
                deferred=None, audit=[], handoffs=0, registered=0, match=None)
        elif name == 'attached' and returned:
            m = self.members[local['slug']]
            self.invalid |= m.org is not value or m.owner is not local['owner']
            m.attached = True
        elif name in ('load','schema','light','legacy','full','layout','defer'):
            self.reader(name, event, frame, value)
        elif name in ('validate','finish','run','audit','builtin','insert','history','notifications'):
            self.validation(name, returned, frame, value)
        elif name == 'handoff':
            self.transfer(frame, returned)
        elif name in ('info','emit','handler_error'):
            self.log(name, event, frame)
        elif name in ('close','queue','jobs','diagnostics','closed','ack','shutdown'):
            self.shutdown(name, returned, obj, local)

    def reader(self, name, event, frame, value):
        if event == 'line':
            return
        root = frame
        while root is not None and root.f_code is not self.startup.load_code:
            root = root.f_back
        if root is None:
            return
        args = root.f_locals
        m = self.members[args['slug']]
        local = frame.f_locals
        if name == 'load':
            m.org, m.db = value, args['db']
            m.record = self.startup.records[args['slug']]
            # The direct source request and revalidation must both return.
            # Only the original deferred path omits the second request.
            m.bad_read |= m.requests != (1 if m.deferred is not None else 2) or bool(m.reads)
            m.completed.clear()
            m.certificate = None
            self.invalid |= (m.light != args['validation'].light_reads or bool(m.reads)
                             or args['validation'].database is not m.db or args['validation'].active)
            return
        if name == 'defer' and event == 'return':
            m.deferred = value
            self.owners[id(value)] = m
            # The interrupted initial source request has no PY_RETURN.
            self.invalid |= len(m.reads) != 1 or m.first is not None
            m.reads.clear()
            m.first = 'deferred'
        if name == 'schema' and frame.f_back is root:
            self.invalid |= (not local['schema_only'] or local['expected_org_slug'] != args['slug']
                             or local['conn'] is not args['validation'].connection)
            if event == 'enter':
                m.requests += 1
                m.reads.append([id(frame), None, None])
            else:
                token, kind, selected = m.reads.pop()
                if token != id(frame) or kind is None or selected is not value:
                    self.invalid = True
                    m.bad_read = True
                if m.first is None:
                    m.first = kind or 'unknown'
        if event != 'return':
            return
        if name == 'light' and value is not None and local['self'] is args['validation']:
            m.light += 1
            m.certificate = value
        if name in ('full', 'legacy') and m.reads:
            # A legacy sub-read inside sequential validation is not the
            # sequential result, even when both return the same tuple.
            parent = frame.f_back
            while parent and id(parent) != m.reads[-1][0]:
                if parent.f_code is self.full_code:
                    return
                parent = parent.f_back
            if (parent and local['conn'] is args['validation'].connection
                    and local['expected_org_slug'] == args['slug'] and type(value) is tuple
                    and len(value) == 2 and (name == 'legacy' or value[1] is not None)):
                m.completed.append(value)
        if name == 'layout' and m.reads and id(frame.f_back) == m.reads[-1][0]:
            from runtime.infrastructure.workflow_schema_load import SchemaCertificate
            self.invalid |= local['self'] is not args['validation'] or not local['self'].active
            m.reads[-1][2] = value
            if isinstance(value, SchemaCertificate) and m.light and value is m.certificate:
                m.reads[-1][1] = 'light'
                m.certificate = None
            elif any(value is item for item in m.completed):
                # Original result identity also covers a fenced hit on this load.
                m.reads[-1][1] = 'full'
                m.full = True
            m.completed = [item for item in m.completed if item is value]

    def validation(self, name, returned, frame, value):
        if not self.owners:
            return
        local = frame.f_locals
        obj = local.get('self')
        if name in ('insert','history','builtin','notifications'):
            if not returned:
                return
            parent = frame.f_back
            if name == 'insert':
                parent = parent.f_back  # AuditMixin._synchronized
            owner = parent.f_locals.get('self') if parent else None
            m = self.owners.get(id(owner))
            if m is None:
                return
            if name == 'insert':
                from runtime.daemon.coding_startup_validation import PENDING
                payload = local['payload']
                degraded = payload['outcome'] == 'degraded'
                self.invalid |= (local['action'] != 'workflow_startup_validation'
                    or type(value) is not int or value <= 0
                    or obj._conn is not parent.f_locals['conn'] or local['task_id'] != ''
                    or payload['outcome'] != parent.f_locals['outcome']
                    or payload['org_slug'] != owner.slug or payload['reason'] != owner.reason
                    or owner.reason != (PENDING if degraded else None)
                    or (degraded and owner.seconds is not None)
                    or payload['validation_seconds'] != owner.seconds or local['agent'] != 'daemon')
                m.audit.append('commit_' + payload['outcome'])
            elif (name == 'history' and local['startup'] and value.retained[1] is not None
                  and local['conn'] is parent.f_locals['conn'] and local['expected_org_slug'] == owner.slug):
                m.audit.append('history')
            elif name == 'builtin' and obj.org is m.org:
                m.audit.append('builtin')
            elif name == 'notifications' and obj is parent.f_locals.get('queue'):
                m.audit.append('notifications')
            return
        m = self.owners.get(id(obj))
        if m is None:
            return
        if name in ('run','finish'):
            self.invalid |= local['org'] is not m.org
        if name == 'run':
            self.invalid |= asyncio.current_task() is not obj.task or local['state'] is not self.state
        if returned:
            m.audit.append(local['outcome'] if name == 'audit' else name)

    def same_inventory(self, orgs):
        state = self.state
        return (bool(orgs) and not state.broken_orgs and not state._startup_held_orgs
                and orgs.keys() == self.members.keys()
                and all(org is self.members[slug].org and org.db is self.members[slug].db
                        and org.slug == slug and org.root == self.members[slug].root
                        and not org._startup_publication_held and not org._local_close_complete
                        for slug, org in orgs.items()))

    def built(self, state, manifest, orgs):
        try:
            self.invalid |= self.builder_seen or bool(self.samples)
            self.builder_seen = True
            roots = {slug: Path(manifest['active_runtime']) / 'orgs' / slug for slug in manifest['roster']}
            self.invalid |= (state is not self.state or not self.same_inventory(orgs)
                or len(roots) != manifest['configured_orgs'] or len(self.discovered) != len(roots)
                or dict(self.discovered) != roots or state.workflow_setup_roots != roots)
            for slug, m in self.members.items():
                m.pending = m.org._workflow_light_audit_pending
                self.invalid |= (m.first is None or not m.attached or m.root != roots[slug]
                    or not m.owner['startup_acquisition'] or not m.owner['load_returned']
                    or m.owner['org'] is not m.org or m.owner['root'] != m.root or m.owner['load_db'] is not m.db
                    or not m.record['acquisition'] or m.pending is not bool(m.light)
                    or m.db._org_access_fence is not m.owner['access_fence']
                    or m.db._org_access_fence._closed)
            self.invalid |= len({id(m.db) for m in self.members.values()}) != len(roots)
            self.invalid |= len({m.db._org_access_fence.database_identity for m in self.members.values()}) != len(roots)
        except Exception:
            self.invalid = True

    def sample(self, orgs, holds):
        try:
            self.samples.append(self.builder_seen and not holds and self.same_inventory(orgs)
                and self.monitor is not None and self.state._workflow_integrity_monitor is self.monitor)
            if len(self.samples) == 2:
                # Smoke and recovery may take time. A later retirement cannot
                # repair a pending owner at the post-validation inventory.
                for m in self.members.values():
                    if m.deferred is not None:
                        m.validated_in_time = self.validated(m)
        except Exception:
            self.invalid = True

    def transfer(self, frame, returned):
        org, monitor = frame.f_locals['org'], frame.f_locals['self']
        m = self.members[org.slug]
        self.invalid |= (org is not m.org or monitor.state is not self.state or monitor.closed
                         or monitor is not self.state._workflow_integrity_monitor
                         or frame.f_back.f_code is not self.app_code)
        if not returned:
            self.invalid |= (not self.builder_seen or bool(self.samples) or self.handoff is not None
                             or self.monitor is not None and self.monitor is not monitor)
            self.monitor = monitor
            m.handoffs += 1
            self.invalid |= org._workflow_light_audit_pending is not m.pending
            self.handoff = (frame, m, set(monitor.tasks))
        else:
            self.invalid |= org._workflow_light_audit_pending or self.handoff[0] is not frame
            added = monitor.tasks - self.handoff[2]
            self.invalid |= len(added) != int(m.pending)
            if added and not m.registered:
                m.registered = None  # task present, registration at INFO unobserved
            self.handoff = None

    def registration(self, caller):
        frame, m, previous = self.handoff
        task = frame.f_locals['task']
        monitor = self.monitor
        if (frame is caller and m.pending and not m.org._workflow_light_audit_pending
                and monitor.tasks - previous == {task} and not task.done()
                and monitor is self.state._workflow_integrity_monitor):
            m.registered += 1
            m.match = target_matches(task, monitor, m.org.slug, m.root, self.attach_code)
        return m.org.slug

    def log(self, name, event, frame):
        from runtime.org_secrets.output import _CLOSED
        local = frame.f_locals
        if name == 'info':
            if event == 'return':
                self.delivery.pop(id(frame), None)
                return
            msg = local['msg']
            if msg == 'workflow_logical_audit_attached org=%s':
                slug = self.registration(frame.f_back)
                self.invalid |= local['args'] != (slug,)
                key = 'attach:' + slug
            elif msg == 'workflow_integrity_monitor_closed cleared=%s':
                self.stop.append('clear_log')
                self.shutdown_invalid |= local['args'] != (True,)
                key = 'clear'
            elif msg == 'Application shutdown complete.':
                self.stop.append('completion')
                key = 'completion'
            else:
                return
            self.delivery[id(frame)] = key
            return
        if event != ('return' if name == 'emit' else 'enter'):
            return
        parent = frame.f_back
        while parent and parent.f_code is not logging.Logger.info.__code__:
            parent = parent.f_back
        if parent is None or (key := self.delivery.get(id(parent))) is None:
            return
        handler = local['self']
        if name == 'handler_error' or not getattr(handler.format, '_org_secret_closed', False):
            self.invalid = True
            return
        # StreamHandler has written and flushed this exact protected string.
        # Compare its span again, after the original child has been reaped.
        stream = handler.stream
        end = os.lseek(stream.fileno(), 0, os.SEEK_CUR)
        msg = local['msg']
        encoded = (msg + handler.terminator).encode(stream.encoding, stream.errors)
        self.events.append([key, end - len(encoded), end, hashlib.sha256(encoded).hexdigest(), msg == _CLOSED])

    def shutdown(self, name, returned, obj, local):
        if name == 'close':
            self.shutdown_invalid |= (obj is not self.monitor or self.state._workflow_integrity_monitor is not None
                                      or obj.state is not self.state)
            if not returned:
                self.stop.append('clear')
                return
            self.tasks_idle = obj.closed and not obj.tasks
            self.helpers_idle = not obj.in_flight
        elif not returned:
            return
        elif name == 'ack':
            if local['message']['type'] != 'lifespan.shutdown.complete':
                return
            self.lifespan = obj
            self.shutdown_invalid |= not obj.shutdown_event.is_set() or obj.shutdown_failed
        elif name == 'shutdown':
            self.shutdown_invalid |= (obj is not self.lifespan or obj.should_exit or obj.error_occurred
                                      or obj.shutdown_failed or not obj.shutdown_event.is_set())
        elif name == 'jobs':
            self.jobs_idle = (not self.jobs._INFLIGHT and
                all(row.task.done() for row in self.jobs._RUNNER_TASKS.values()))
        elif name == 'diagnostics':
            if 'closed' in self.stop or 'diagnostics' in self.stop:
                return
            self.shutdown_invalid |= obj is not self.state
        elif name == 'queue':
            self.shutdown_invalid |= obj is not self.state.queue or bool(obj._native_work) or not successful(obj._stop_task)
        elif name == 'closed':
            self.shutdown_invalid |= (obj is not self.state or not obj._shutdown_complete or bool(obj.orgs)
                or bool(obj._startup_held_orgs) or bool(obj._retiring_orgs)
                or any(not m.org._local_close_complete or not m.db._org_access_fence._closed
                       for m in self.members.values()))
        self.stop.append(name)

    def validated(self, m):
        owner = m.deferred
        if m.bad_read or owner is not getattr(m.db, '_coding_startup_validation', None):
            return False
        if owner is None:
            return m.first in ('light','full') and not m.record['defer_attempted']
        record = m.record
        error = record['error']
        return (m.first == 'deferred' and record['selection'] == 'full' and error['sqlite_code'] == 9 and error['dimension'] == 'deadline'
                and error['interrupted'] and error['original_meter'] and error['deadline_reached']
                and record['transaction'] is False and record['deadline_predicate'] and record['eligible']
                and record['installed'] and owner.slug == m.org.slug and owner.reason is None
                and owner.identity == m.db._org_access_fence.database_identity
                and successful(owner.task) and type(owner.seconds) is float
                and math.isfinite(owner.seconds) and owner.seconds >= 0
                and m.audit == ['commit_degraded','degraded','history','validate','builtin','finish',
                                'commit_validated','validated','notifications','run'])

    def freeze(self):
        rows = {}
        for slug, m in self.members.items():
            rows[slug] = dict(light=m.light, full=m.full or m.deferred is not None,
                deferred=m.deferred is not None,
                validated=(m.deferred is None or m.validated_in_time) and self.validated(m),
                pending=m.pending, handoffs=m.handoffs, registered=m.registered, match=m.match)
        valid = (self.builder_seen and not self.invalid and not self.startup.incomplete and self.samples == [True, True]
                 and self.monitor is not None and not self.monitor.attempted and self.handoff is None)
        return dict(rows=rows, valid=valid, events=self.events.copy())

    def final(self):
        return dict(tasks_idle=self.tasks_idle, helpers_idle=self.helpers_idle, jobs_idle=self.jobs_idle,
            startup_intact=not self.invalid,
            settled=not self.shutdown_invalid and not self.startup.incomplete and not self.monitor.attempted
                and self.stop == ['clear','close','clear_log','queue','jobs','diagnostics','closed',
                                  'ack','completion','shutdown'],
            events=self.events.copy())


def configured(active):
    roots = []
    for path in (active / 'orgs').iterdir():
        if path.is_dir() and (path / 'org').is_dir():
            if path.resolve() != path or (path / 'org').is_symlink():
                raise ValueError('ambiguous_org_inventory')
            roots.append(path.name)
    return sorted(roots)


def reconcile(summary, facts, roster, delivered):
    rows = facts['rows']
    if not roster or sorted(rows) != roster or len(set(roster)) != len(roster):
        return False
    owed = set()
    summary.update(configured=len(roster), full=0, deferred=0, light=0, registered=0, matched=0,
                   mismatched=0, validation=True, zero_proved=False)
    valid = facts['valid'] is True
    unknown_registration = False
    for slug, row in rows.items():
        if (any(type(row[key]) is not bool for key in ('full','deferred','pending','validated'))
                or any(type(row[key]) is not int or not 0 <= row[key] < 2**31
                       for key in ('light','handoffs'))
                or (row['registered'] is not None and
                    (type(row['registered']) is not int or not 0 <= row['registered'] < 2**31))):
            return False
        light = row['light'] > 0
        if light:
            owed.add(slug)
        summary['full'] += int(row['full'] and row['validated'])
        summary['deferred'] += int(row['deferred'])
        summary['light'] += int(light)
        if row['registered'] is None:
            unknown_registration = True
        else:
            summary['registered'] += row['registered']
        summary['matched'] += int(row['match'] is True)
        summary['mismatched'] += int(row['match'] is False)
        summary['validation'] &= row['validated'] and (row['full'] or light)
        valid &= (row['pending'] == light and row['handoffs'] == 1 and row['registered'] == int(light)
                  and (row['match'] is True if light else row['match'] is None))
    if unknown_registration:
        summary['registered'] = None
    valid &= (summary['validation'] and summary['pending'] == summary['attached'] == len(owed) == len(delivered)
              and set(delivered) == owed)
    if valid and not owed and delivered == [] and summary['suppressed'] is not None:
        summary['zero_proved'] = True
        summary['load_before_light_attach'] = True
    return valid and summary['load_before_light_attach']


def grade_copy(report, path, proof, manifest):
    """Authenticate each daemon interval against the final, exclusive stream."""
    if not manifest or not proof or len(report['boots']) != 2:
        return
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1 or info.st_uid != os.getuid()
            or proof['log'] != [info.st_dev, info.st_ino] or proof['challenge'] != manifest['challenge']):
        return
    data = path.read_bytes()
    valid = data.count(b'workflow_logical_audit_attached org=') == sum(b['attached'] for b in report['boots'])
    previous = 0
    phases = proof['phases']
    if len(phases) != 2:
        return
    for i, (phase, name, summary) in enumerate(zip(phases, ('unfinished','recovery'), report['boots'])):
        start, end = phase['start'], phase['end']
        facts = phase['facts']
        expected = dict(challenge=manifest['challenge'], role='copy', phase=name, pid=phase['pid'])
        if (type(start) is not int or type(end) is not int or not previous <= start < end <= len(data)
                or type(phase['pid']) is not int or phase['pid'] < 1 or facts['identity'] != expected
                or type(phase['exit']) is not int or phase['exit'] != (-9 if not i else 0)
                or type(facts['identity']['pid']) is not int):
            return
        previous = end
        interval = data[start:end]
        marker = ('private_integrity_org_load_complete pending=%d\n' % summary['pending']).encode()
        valid &= interval.count(b'private_integrity_org_load_complete pending=') == interval.count(marker) == 1
        events = facts['events']
        if i:
            final = proof['final']
            if (final['identity'] != expected or type(final['identity']['pid']) is not int
                    or final['events'][:len(events)] != events
                    or any(event[0].startswith('attach:') for event in final['events'][len(events):])):
                return
            valid &= final['startup_intact'] is True
            events = final['events']
            report.update({k: final[k] for k in ('tasks_idle','helpers_idle','jobs_idle')})
            report['shutdown'] = (report['monitor_clear_close_before_shutdown_complete']
                and all(final[k] is True for k in ('settled','tasks_idle','helpers_idle','jobs_idle')))
        delivered = []
        other = []
        seen = start + interval.find(marker) + len(marker)
        suppressed = 0
        attempted = []
        for key, begin, offset, digest, hidden in events:
            if (type(begin) is not int or type(offset) is not int or not seen <= begin < offset <= end
                    or type(hidden) is not bool or hashlib.sha256(data[begin:offset]).hexdigest() != digest):
                return
            seen = offset
            if key.startswith('attach:'):
                attempted.append(key.removeprefix('attach:'))
            if hidden:
                # A protected refusal is evidence of suppression only. Even a
                # full-only boot must deliver its required shutdown events.
                valid = False
                if not data.endswith(b'org_secret_diagnostic_unavailable\n', start, offset):
                    return
                suppressed += 1
                continue
            if key.startswith('attach:'):
                valid &= not other
                slug = key.removeprefix('attach:')
                delivered.append(slug)
                suffix = 'workflow_logical_audit_attached org=' + slug
            else:
                other.append(key)
                suffix = {'clear':'workflow_integrity_monitor_closed cleared=True',
                          'completion':'Application shutdown complete.'}[key]
            valid &= data.endswith((suffix + '\n').encode(), start, offset)
        expected_calls = [s for s, row in facts['rows'].items() if row['pending'] and row['handoffs']]
        summary['suppressed'] = suppressed if sorted(attempted) == sorted(expected_calls) else None
        valid &= summary['suppressed'] is not None
        ordered = other == (['clear','completion'] if i else [])
        if i:
            report['shutdown'] &= ordered
        else:
            valid &= ordered
        valid &= reconcile(summary, facts, manifest['roster'], delivered)
    # A missing or duplicate load outside a child interval must not
    # establish an empty roster or borrow an event from the next boot.
    valid &= data.count(b'private_integrity_org_load_complete pending=') == 2
    report['copy_build_match'] = True
    report['copy'] = valid
