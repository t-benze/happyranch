"""Local observations of original calls in the qualified QA process only."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import os
import sqlite3
import sys
import threading
from types import FrameType
from typing import Callable, Iterator


@contextmanager
def watching(observer: object, functions: dict, lines: tuple = ()) -> Iterator[None]:
    """Code-local events, including in native worker threads. Never wrap a reader
    or install a SQLite hook. An observation error cannot replace the operation.
    """
    monitor = sys.monitoring
    tool = next(i for i in (3, 4) if monitor.get_tool(i) is None)
    monitor.use_tool_id(tool, 'private runtime copy')
    names = {fn.__code__: name for fn, name in functions.items()}
    events = monitor.events

    def callback(event: str) -> Callable:
        def record(code: object, offset: int, value: object = None) -> None:
            try:
                observer.observe(names[code], event, sys._getframe(1), value)
            except Exception:
                observer.incomplete = True
        return record

    try:
        monitor.register_callback(tool, events.PY_START, callback('enter'))
        monitor.register_callback(tool, events.PY_RETURN, callback('return'))
        monitor.register_callback(tool, events.LINE, callback('line'))
        for code, name in names.items():
            monitor.set_local_events(tool, code, events.PY_START | events.PY_RETURN |
                                     (events.LINE if name in lines else 0))
        yield
    finally:
        for code in names:
            monitor.set_local_events(tool, code, 0)
        for event in (events.PY_START, events.PY_RETURN, events.LINE):
            monitor.register_callback(tool, event, None)
        monitor.free_tool_id(tool)


def reader_error(error: BaseException) -> dict:
    from runtime.workflows import sequential_jobs as jobs
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from runtime.workflows.sequential_history import _ReadBudget

    cause = error.__cause__
    typed = isinstance(cause, ReadExhaustion)
    meter = cause.allowance if typed and type(cause.allowance) is _ReadBudget else None
    interrupt = typed and cause.code == 'interrupted'
    stage = 'reader'
    trace = error.__traceback__
    while trace:
        if trace.tb_frame.f_code is jobs._receipt.__code__:
            action = trace.tb_frame.f_locals.get('action')
            stage = {jobs.WAIT: 'wait', jobs.CLOSED: 'closed', jobs.RESUMED: 'resumed'}.get(action, 'receipt')
        trace = trace.tb_next
    return dict(stage=stage, sqlite_code=getattr(error, 'sqlite_errorcode', None),
                cause='exhaustion' if typed else 'absent' if cause is None else 'other',
                dimension=cause.dimension if typed and cause.dimension in ('sql', 'deadline') else None,
                interrupted=interrupt, original_meter=meter is not None,
                steps=meter.sql_steps if meter else None, limit=meter.sql_limit if meter else None,
                deadline_reached=True if meter and interrupt and cause.dimension == 'deadline' else None)


class Locator:
    """Spend on entry to the first WAIT and latest locator, never a refunded charge."""

    def __init__(self, record: dict) -> None:
        self.record = record
        self.incomplete = False
        record.update(first_wait_steps=None, locator_steps=None, locators=0, discoveries=0)

    def observe(self, name: str, event: str, frame: FrameType, value: object) -> None:
        from runtime.workflows.sequential_jobs import WAIT
        if event != 'enter':
            return
        if name == 'discover':
            self.record['discoveries'] += 1
        elif name == 'receipt' and frame.f_locals.get('budget') is not None:
            self.record['locators'] += 1
            self.record['locator_steps'] = frame.f_locals['budget'].sql_steps
            if frame.f_locals['action'] == WAIT and self.record['first_wait_steps'] is None:
                self.record['first_wait_steps'] = self.record['locator_steps']


class Startup:
    """One first-read record per startup attachment, separate from later reads."""

    def __init__(self) -> None:
        self.records = {}
        self.incomplete = False
        self.current = threading.local()
        self.owners = {}
        self.boot = None

    def watch(self) -> object:
        from runtime.daemon import coding_startup_validation as validation
        from runtime.daemon.org_state import OrgState
        from runtime.infrastructure import workflow_schema_load as load
        from runtime.workflows import sequential_history, sequential_jobs, sequential_run_read_set

        self.load_code = OrgState._load_fenced.__code__
        owner = validation.CodingStartupValidation
        return watching(self, {
            OrgState._load_fenced: 'load', load.read_workflow_schema_for_org_load: 'schema',
            load._LoadValidation.read_layout: 'layout', load._complete_sequential: 'full',
            sequential_history._read_layout: 'structure', sequential_run_read_set.use_run_read_set: 'operational',
            sequential_jobs._receipt: 'receipt', sequential_jobs.discover_result: 'discover',
            validation.deadline_interrupt: 'predicate',
            owner.defer: 'defer', owner.event: 'audit',
            **(self.boot.functions() if self.boot else {}),
        }, ('load',))

    def observe(self, name: str, event: str, frame: FrameType, value: object) -> None:
        from runtime.infrastructure.workflow_schema_load import SchemaCertificate
        if self.boot and name not in ('structure','operational','receipt','discover','predicate'):
            try:
                self.boot.observe(name, event, frame, value)
            except Exception:
                self.boot.invalid = True
            if name not in ('load','schema','layout','full','defer','audit'):
                return
        args = frame.f_locals
        if name == 'audit':
            record = self.owners.get(id(args['self']))
            if record is not None and event == 'return':
                outcome = args['outcome']
                if outcome in ('degraded', 'validated', 'unavailable'):
                    record['degraded_audit' if outcome == 'degraded' else 'final_audit'] = outcome
            return
        if name in ('receipt', 'discover') and not getattr(self.current, 'schema', None):
            return
        if name == 'load' and event == 'enter':
            self.current.root = id(frame)
            self.current.active = self.current.schema = None
            return
        root = frame
        for _ in range(64):
            if root is None:
                return
            if root.f_code is self.load_code:
                break
            root = root.f_back
        else:
            return
        if id(root) != getattr(self.current, 'root', None):
            return
        record = self.current.active
        if name == 'schema' and frame.f_back is root and event == 'enter' and record is None:
            attachment = root.f_locals.get('attachment_owner')
            record = dict(schema_only=args['schema_only'], pending=None, operational=None,
                          selection=None, acquisition=bool(attachment and attachment.get('startup_acquisition')),
                          transaction=None, deadline_predicate=None, eligible=None, defer_attempted=False,
                          installed=False, degraded_audit=None, final_audit=None, light_reads=None,
                          light_pending=None)
            self.current.locator = Locator(record)
            self.current.active = record
            self.current.schema = id(frame)
            self.records.setdefault(root.f_locals['slug'], record)
        if record is None:
            return
        if name == 'load':
            error = args.get('exc')
            if (event == 'line' and isinstance(error, sqlite3.OperationalError)
                    and error is sys.exception() and 'error' not in record and self.current.schema):
                # The first except body runs after snapshot unwind under the original RLock.
                record['error'] = reader_error(error)
                record['transaction'] = args['db'].in_transaction
                if not record['acquisition']:
                    record['eligible'] = False
                self.current.schema = None
            if event == 'return':
                record.update(light_reads=args['validation'].light_reads,
                              light_pending=value._workflow_light_audit_pending)
                self.current.active = None
        elif name == 'predicate' and frame.f_back is root and event == 'return':
            record['deadline_predicate'] = value
            if not value or record['transaction'] is True:
                record['eligible'] = False
        elif name == 'defer' and frame.f_back is root:
            record.update(eligible=True, defer_attempted=True)
            if event == 'return' and value is getattr(args['db'], '_coding_startup_validation', None):
                record['installed'] = True
                self.owners[id(value)] = record
        elif self.current.schema:
            if name == 'schema' and id(frame) == self.current.schema and event == 'return':
                self.current.schema = None
            elif name == 'layout' and event == 'return':
                if isinstance(value, SchemaCertificate):
                    record['selection'] = 'light'
                elif args.get('saved') and value is args['saved'][1]:
                    record['selection'] = 'reused'
            elif name == 'structure' and event == 'return' and record['pending'] is None:
                record['pending'] = value[0].pending
            elif name == 'operational' and event == 'return' and record['operational'] is None:
                record['operational'] = value
            elif name == 'full' and event == 'enter':
                record['selection'] = 'full'
            elif name in ('receipt', 'discover'):
                self.current.locator.observe(name, event, frame, value)


STEPS = ('persist', 'pause', 'ownership', 'classification', 'enqueue', 'put', 'dequeue',
         'attachment', 'filter', 'dispatcher_ready', 'dispatcher_ownership', 'admission',
         'worker', 'run_filter', 'run_ready', 'eligible', 'prepare', 'grant', 'backend_prepare',
         'commit', 'launch', 'enforcement', 'running', 'binding')


class Publication:
    """Single request, exact attachment, item, invocation and handle. No task polling here."""

    def __init__(self, manifest: dict, org: object, queue: object) -> None:
        self.manifest, self.org, self.queue = manifest, org, queue
        self.task = self.item = self.invocation = self.request = self.pending = None
        self.backend = self.running = self.generation = self.cg = self.ctx = None
        self.steps = {}
        self.pending_calls: dict[str, tuple[int, FrameType]] = {}
        self.refusal = None
        self.incomplete = False
        self.lock = threading.Lock()
        self.caught = self.completed_pair = self.witness = self.work = None

    def watch(self, allowed: Callable) -> object:
        from runtime.daemon import runner
        from runtime.daemon.dispatcher import Dispatcher
        from runtime.daemon.queue import TaskQueue, _TrackedAsyncQueue
        from runtime.daemon.routes.tasks import persist_root_task
        from runtime.infrastructure.task_pause_controls import TaskPauseStore
        from runtime.orchestrator import authority, host_supervisor as host, task_pause
        from runtime.org_secrets.store import OrgSecrets
        from runtime.platform.linux_systemd import LinuxSystemdBackend as Linux
        from runtime.workflows.recovery import classify_task
        self.publisher = runner.enqueue_task.__code__
        filters = (Dispatcher.task_admission_allowed, type(self.org.orchestrator).run_step)
        self.filters = tuple(fn.__code__ for fn in filters)
        self.callers = tuple(getattr(fn, 'original_code', None) for fn in filters)
        from runtime.org_secrets.names import SecretError
        self.secret_error = SecretError
        self.ready_code = OrgSecrets.ready.__code__
        return watching(self, {
            persist_root_task: 'persist', runner.enqueue_task: 'publisher',
            TaskPauseStore.held_uncommitted: 'pause', classify_task: 'ownership',
            authority._classify_generation_enqueue: 'classification',
            authority.enqueue_task_generation_aware: 'receipt', TaskQueue.enqueue: 'enqueue',
            asyncio.Queue._put: 'put', _TrackedAsyncQueue._get: 'dequeue', TaskQueue._submit: 'attachment',
            allowed: 'filter', Dispatcher.task_admission_allowed: 'admission', OrgSecrets.ready: 'ready',
            Dispatcher.worker_started: 'worker', task_pause.eligible: 'eligible',
            task_pause.TaskInvocation.prepare: 'prepare', task_pause.TaskInvocation.commit: 'commit',
            host.AdmissionController.acquire: 'grant', Linux.prepare: 'backend_prepare',
            Linux.launch: 'launch', Linux._session_limits_applied: 'enforcement',
            host._AttemptContext.bind_running: 'binding', host._AttemptContext.freeze_terminal: 'terminal',
        }, ('ready',))

    def caught_reason(self, frame):
        # Only the except body's return False in the original ready().
        error = sys.exception()
        if (frame.f_lineno == self.ready_code.co_firstlineno + 5 and type(error) is self.secret_error
                and type(error.code) is str and error.code in ('key_locked', 'store_unavailable')):
            return error.code

    def sample_catch(self, frame):
        # No second acquisition on LINE. Consume once on the original return.
        try:
            if self.caught is None or self.caught[0] != id(frame):
                return
            reason = self.caught_reason(frame)
            if reason:
                self.caught = (id(frame), reason if len(self.caught) == 1 else None)
        except Exception:
            self.caught = None

    def mark(self, step: str, passed: bool | None, frame: FrameType | None = None) -> None:
        if self.steps.get(step) is not None:
            self.incomplete = True
            return
        self.steps[step] = passed
        if passed is None and frame is not None:
            self.pending_calls[step] = threading.get_ident(), frame
        else:
            self.pending_calls.pop(step, None)
        if passed is False and self.refusal is None:
            self.refusal = step

    def observe(self, name: str, event: str, frame: FrameType, result: object) -> None:
        if event == 'line':
            self.sample_catch(frame)
            return
        with self.lock:
            self.transition(name, event == 'return', frame, result)

    def transition(self, name: str, returned: bool, frame: FrameType, result: object) -> None:
        local = frame.f_locals
        parent = frame.f_back
        obj = local.get('self')
        done = True if returned else None
        if name == 'persist':
            if (returned and local['org'] is self.org and result.assigned_agent == self.manifest['agent']
                    and result.brief == self.manifest['nonce'] and self.org.slug == self.manifest['org']):
                self.mark(name, True)
                self.task = result.id
            return
        if self.task is None or self.incomplete:
            return
        pair = self.org.slug, self.task
        if name in ('put', 'dequeue'):
            if not returned or obj is not self.queue._queue:
                return
            item = result if name == 'dequeue' else local['item']
            if item[:2] == pair:
                if name == 'put':
                    self.item = item
                self.mark(name, item is self.item)
        elif name == 'attachment':
            if returned and obj is self.queue and local['item'] is self.item:
                self.work = result
                self.mark(name, result is not None and result.attachment is self.org)
        elif name == 'ready':
            if (obj is self.org.orchestrator._org_secrets and parent.f_locals.get('task_id') == self.task
                    and parent.f_code.co_name in ('task_admission_allowed', 'run_step')):
                step = 'dispatcher_ready' if parent.f_code.co_name == 'task_admission_allowed' else 'run_ready'
                try:
                    index = int(step == 'run_ready')
                    if not returned:
                        self.caught = None
                        if (parent.f_code is self.callers[index] and parent.f_back.f_code is self.filters[index]
                                and self.work.item is self.item and self.work.attachment is self.org
                                and parent.f_locals['metadata'] is self.item[2]
                                and (parent.f_locals['self'] is self.org.orchestrator if index else
                                     parent.f_locals['attachment'] is self.org)):
                            self.caught = (id(frame),)
                    else:
                        pair, self.caught = self.caught, None
                        if (result is False and pair and len(pair) == 2 and pair[0] == id(frame)
                                and self.pending_calls.get(step) == (threading.get_ident(), frame)):
                            self.completed_pair = (step, pair[1])
                except Exception:
                    self.caught = None
                self.mark(step, result if returned else None, frame)
        elif name == 'eligible':
            if (local['orch'] is self.org.orchestrator and local['task'].id == self.task
                    and parent.f_code.co_name == '_run_step_owned'):
                self.mark(name, result if returned else None, frame)
        elif name in ('prepare', 'commit'):
            if obj.orch is not self.org.orchestrator or obj.task.id != self.task:
                return
            if name == 'prepare' and not returned:
                self.invocation = obj
                self.session = obj.session_id
            if obj is self.invocation:
                if obj.session_id != self.session or obj.agent != self.manifest['agent']:
                    self.incomplete = True
                    return
                self.mark(name, (obj.prepare_complete if name == 'prepare' else result and obj.admitted)
                          if returned else None, frame)
        elif name == 'grant':
            if (self.invocation is not None and parent.f_locals.get('task_invocation') is self.invocation
                    and local['request'].invocation_kind == 'task'):
                self.request = local['request']
                self.mark(name, result is not None if returned else None, frame)
                if returned and result is not None:
                    self.ctx = result.ctx
        elif name == 'backend_prepare':
            if self.request is not None and local['request'] is self.request:
                self.mark(name, done, frame)
                if returned:
                    self.backend, self.pending = obj, result
        elif name == 'launch':
            if self.pending is not None and local['pending'] is self.pending and obj is self.backend:
                if not returned:
                    self.mark('launch', True)
                    self.mark('running', None, frame)
                else:
                    self.running = result
                    self.generation = local['state'].invocation_id
                    self.mark('running', local['cg'] == self.cg and result.token == self.pending.token)
        elif name == 'enforcement':
            if obj is self.backend and parent.f_locals.get('pending') is self.pending:
                self.cg = local['cg']
                self.mark(name, result[0] if returned else None, frame)
        elif name == 'terminal':
            if (obj is self.ctx and returned and 'launch' in self.steps and self.running is None
                    and self.steps.get('running') is None):
                self.mark('running', False)
        elif name == 'binding':
            if obj is self.ctx and local['running'] is self.running:
                self.mark(name, done, frame)
        elif local.get('task_id') == self.task:
            if name == 'pause' and parent.f_code is self.publisher and obj.db is self.org.db:
                self.mark(name, done, frame)
            elif name == 'ownership' and local['db'] is self.org.db:
                if parent.f_code is self.publisher:
                    self.mark(name, result.kind == 'legacy' if returned else None, frame)
                elif parent.f_code.co_name == 'task_admission_allowed':
                    self.mark('dispatcher_ownership', result.kind == 'legacy' if returned else None, frame)
            elif name in ('classification', 'receipt') and local['orch'] is self.org.orchestrator:
                self.mark(name, result == 'ordinary' if returned else None, frame)
            elif name == 'filter' and local['slug'] == pair[0] and parent.f_code in self.filters:
                self.mark('filter' if parent.f_code is self.filters[0] else 'run_filter', result if returned else None, frame)
            elif local.get('slug') == pair[0]:
                if name == 'enqueue' and obj is self.queue:
                    # The native publisher calls enqueue again on its loop.
                    if returned and local.get('current') is local.get('loop'):
                        self.mark(name, True)
                        if obj._stopping and 'put' not in self.steps:
                            self.mark('put', False)
                elif name in ('admission', 'worker') and local.get('attachment', local.get('kwargs', {}).get('attachment')) is self.org:
                    self.mark(name, result if name == 'admission' and returned else done, frame)
                elif name == 'publisher' and local['state'].queue is self.queue:
                    self.mark(name, done, frame)

    def in_flight(self, step: str | None) -> bool | None:
        # PY_RETURN omits exceptional exits. Check only the selected frame by
        # identity, without enabling global unwind events or reading locals.
        if step is None or step not in self.pending_calls:
            return False
        thread, selected = self.pending_calls[step]
        try:
            current = sys._current_frames().get(thread)
            for _ in range(64):
                if current is None:
                    return False
                if current is selected:
                    return True
                current = current.f_back
        except Exception:
            pass
        return None

    def snapshot(self, task_id: str) -> tuple:
        with self.lock:
            joined = not self.incomplete and self.task == task_id
            steps = self.steps.copy() if joined else {}
            missing = next((s for s in STEPS if steps.get(s) is not True), None)
            # A direct private preparation/commit may stop without a host
            # request. Keep grant and backend preparation unobserved there.
            if joined and steps.get('prepare') and 'grant' not in steps:
                missing = 'launch' if steps.get('commit') else 'commit'
            last = next((s for s in reversed(STEPS) if steps.get(s) is True), None)
            reason = None
            if (joined and self.witness is not None and self.witness is self.completed_pair
                    and missing == self.refusal == self.witness[0] and steps.get(missing) is False
                    and all(steps.get(s) is True for s in (*STEPS[:STEPS.index(missing)], 'receipt', 'publisher'))):
                reason = self.witness[1]
            trace = dict(joined=joined, steps=steps, ready_reason=reason, refusal=self.refusal if joined else None,
                         missing=missing, last=last, in_flight=self.in_flight(missing) if joined else False)
            return (trace, self.session if joined and self.invocation else None,
                    (self.backend, self.running, self.cg, self.generation) if joined and self.running else None)


LIMITS = ('memory.high', 'memory.max', 'pids.max')


def native_sample(handle: tuple | None, marker: dict, manifest: dict, deadline: float) -> dict:
    """Require two complete matching observations of each selected native fact."""
    from runtime.platform.enforcement_policy import TASK_ENFORCEMENT_POLICY as policy

    facts = dict.fromkeys(('identity', 'live', 'membership', 'generation', *LIMITS))
    if not handle or not handle[2]:
        return facts
    backend, running, cg, generation = handle
    root = running.root_pid
    pid = marker.get('stub_pid', root)
    if type(pid) is not int or pid <= 1 or root <= 1:
        return facts
    expected = (policy.memory_high_bytes, policy.memory_max_bytes, policy.tasks_max)
    try:
        stat = os.stat(backend._cgroup_root, follow_symlinks=False)
        if [stat.st_dev, stat.st_ino] != manifest['cgroup_identity']:
            facts['membership'] = False
            return facts
        units, identities, lives, memberships = [], [], [], []
        limits = {name: [] for name in LIMITS}
        for _ in range(2):
            unit = backend._cleanup_unit(running.token, deadline)
            if unit.result == 'ok':
                units.append(unit.invocation == generation and unit.cgroup == cg and unit.active == 'active')
            # The marker alone never selects a process for a signal. Verify
            # lineage and starts from this handle, including a separate child.
            proc = backend._reader.read_process(root)
            child = proc
            if pid != root:
                # A PID read from a marker cannot nominate an arbitrary target.
                child = None
                if running.start_identity:
                    descendants = backend._census.descendants(root, running.start_identity)
                    child = next((p for p in descendants if p.pid == pid), None)
            # The census can omit unreadable children. Only an observed
            # contradiction disproves identity, even if membership is known.
            if proc is not None and running.start_identity and proc.start_identity:
                if proc.pid != root or proc.start_identity != running.start_identity:
                    identities.append(False)
                elif child is not None and child.start_identity:
                    expected_start = marker.get('stub_start', running.start_identity)
                    identities.append(child.pid == pid and child.start_identity == expected_start)
            if proc is not None and child is not None:
                if proc.state and child.state:
                    lives.append(proc.state not in ('Z', 'X') and child.state not in ('Z', 'X'))
            elif proc is None:
                try:
                    os.stat(f'/proc/{root}')
                except FileNotFoundError:
                    lives.append(False)
            try:
                fd = backend._open_cgroup(cg)
            except OSError:
                continue
            try:
                for name, want in zip(LIMITS, expected):
                    try:
                        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)) as stream:
                            raw = stream.read(128)
                        if len(raw) < 128:
                            limits[name].append(raw.strip() == str(want))
                    except (OSError, UnicodeError):
                        pass
                with os.fdopen(os.open('cgroup.procs', os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)) as stream:
                    raw = stream.read(65537)
                    if len(raw) <= 65536:
                        members = set(raw.split())
                        memberships.append(str(root) in members and str(pid) in members)
            except (OSError, UnicodeError):
                pass
            finally:
                os.close(fd)
        for key, values in (('identity', identities), ('live', lives), ('generation', units),
                            ('membership', memberships), *limits.items()):
            facts[key] = False if False in values else True if len(values) == 2 else None
        if facts['generation'] is not True and facts['membership'] is True:
            facts['membership'] = facts['generation']
    except (OSError, UnicodeError, ValueError):
        pass
    return facts
