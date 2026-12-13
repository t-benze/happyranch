"""Report-only logical audit custody and durable continuation, separate from I1b.

The daily helper owns one bounded cycle. A future eligible-light-attach caller
can use this same helper; no startup caller is installed here.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import fcntl
import hashlib
import os
from pathlib import Path
import sqlite3
import stat
import time
import uuid
from collections.abc import Iterator

from runtime.daemon._disk_sweep_fs import directory
from runtime.daemon.org_integrity_monitor import (
    _audit, _db_identity, _json, _report_dir, _safe_read, runtime_key,
)
from runtime.workflows.sequential_logical_audit import (
    AUTHOR_DOMAINS, DOMAINS, REMAINING, SOURCE_DOMAINS, PageFailure, check_page, initial_position, pending_partition_page, skipped_position,
)
from runtime.workflows.sequential_logical_partition import pending_gap, split_pending
from runtime.workflows.sequential_logical_inventory import (
    INVENTORY_TABLES, compatibility_page, inventory_page,
)

FORMAT = 'workflow-logical-audit@1'
FINDING_ACTION = 'workflow_logical_integrity_finding'
# New worker scheduling allowance, not a change to any existing read budget.
# Includes retries and the eligibility snapshot; never more than eight pages.
PAGE_BUDGET = 8
CHECKPOINT_LIMIT = 1048576


@contextmanager
def _snapshot(root: Path, deadline: float, expected: str | None = None) -> Iterator[sqlite3.Connection]:
    from runtime.infrastructure.org_access_fence import org_access
    with org_access(root, deadline=min(deadline, time.monotonic() + .5)):
        before = _db_identity(root, deadline)
        if expected is not None and hashlib.sha256(_json(before)).hexdigest() != expected:
            raise ValueError('audit_identity_changed')
        conn = sqlite3.connect((root / 'happyranch.db').as_uri() + '?mode=ro',
                              uri=True, timeout=max(0, min(.5, deadline - time.monotonic())))
        try:
            conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1048576)
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            yield conn
            if _db_identity(root, deadline) != before:
                raise ValueError('audit_identity_changed')
        finally:
            conn.close()


def _initial() -> dict:
    return dict(format=FORMAT, next_domain=0, positions={key: initial_position(key) for key in DOMAINS},
                retries=[], pages=0, rows=0, findings=0, scheduled_date=None,
                database_identity=None, coverage={key: 0 for key in DOMAINS},
                outcome='incomplete', remaining=list(REMAINING))


def _load(parent: int) -> dict:
    try:
        value = _safe_read(parent, 'logical-checkpoint.json', CHECKPOINT_LIMIT)
    except FileNotFoundError:
        return _initial()
    # Additive domains inherit no coverage; preserve all original cursor/retry custody.
    added = {'consumption_receipts', 'consumed_notifications', 'settings', 'settings_operations', *INVENTORY_TABLES, *SOURCE_DOMAINS, *AUTHOR_DOMAINS}
    if (value['format'] != FORMAT or not set(DOMAINS) - added <= set(value['positions']) <= set(DOMAINS)
            or type(value['next_domain']) is not int or not 0 <= value['next_domain'] < len(DOMAINS)
            or type(value['retries']) is not list
            or any(type(value[key]) is not int or value[key] < 0 for key in ('pages', 'rows', 'findings'))):
        raise ValueError('invalid_logical_checkpoint')
    for domain in DOMAINS:
        if domain not in value['positions']:
            value['positions'][domain] = initial_position(domain)
            value['coverage'][domain] = 0
    return value


def _save(parent: int, value: dict) -> None:
    # Unique exclusive residue is never reused after interruption. Old committed
    # checkpoint survives any failure before replace; after replace it is whole.
    body = _json(value, CHECKPOINT_LIMIT)
    pending = 'logical-' + uuid.uuid4().hex + '.pending'
    # _exclusive's original small pipe cap does not apply to this distinct file.
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise ValueError('unsafe_logical_checkpoint')
    os.replace(pending, 'logical-checkpoint.json', src_dir_fd=parent, dst_dir_fd=parent)
    os.fsync(parent)


def _page(root: Path, org: str, domain: str, position: dict,
          job: dict | None, deadline: float, expected: str | None = None, *,
          compatibility: bool = False) -> tuple[dict, dict | None, int]:
    with _snapshot(root, deadline, expected) as conn:
        if domain in INVENTORY_TABLES:
            return inventory_page(conn, org, domain, position, job)
        if compatibility:
            return compatibility_page(conn, org, domain, position,
                                      None if job is not None and job.get('partition') else job)
        if domain == 'pending' and job is not None and job.get('partition'):
            return pending_partition_page(conn, job)
        if job is not None and 'causes' in job and domain == 'events':
            job = None  # an exclusion range is never a semantic replay mark
        return check_page(conn, org, domain, position, job)


def _eligible(root: Path, deadline: float) -> bool:
    from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
    from runtime.workflows.sequential_run_read_set import use_run_read_set
    from runtime.workflows.sequential_run_validation import _selected_layout
    with _snapshot(root, deadline) as conn:
        budget = _ReadBudget(deadline=min(deadline, time.monotonic() + 5))
        with _sql_budget(conn, budget):
            metadata = _selected_layout(conn, budget)
            return use_run_read_set(conn, 'workflow_seq_pending' in metadata, budget)


def _finding(root: Path, org: str, domain: str, job: dict, reason: str, deadline: float) -> None:
    digest = hashlib.sha256(_json(job, CHECKPOINT_LIMIT)).hexdigest()
    if reason == 'not_audited_compatibility':
        selected_range = dict(after_key=job['after'], through_key=job['end'],
                              count=job['count'], keys=job.get('keys', []), causes=job['causes'])
    elif job.get('unlocated'):
        selected_range = dict(unlocated=True)
    elif domain == 'events':
        selected_range = dict(run_rowid=job['mark']['run'], after_sequence=job['mark']['sequence'],
                              through_sequence=job['mark']['high'])
    else:
        selected_range = dict(after_key=job['after'], through_key=job['end'])
    # Empty native task_id semantics remain owned by the existing audit writer.
    _audit(root, dict(format=FORMAT, org=org, domain=domain, range_digest=digest,
        reason=reason, range=selected_range,
        outcome=('not_audited_compatibility' if reason == 'not_audited_compatibility' else
                 'incomplete' if reason.startswith('incomplete') else 'finding'),
        snapshot_identity=None), deadline, action=FINDING_ACTION)


def _cycle(root: Path, org: str, parent: int, state: dict, deadline: float, *, compatibility: bool = False) -> dict:
    state.update(outcome='incomplete', remaining=list(REMAINING))
    current = hashlib.sha256(_json(_db_identity(root, deadline))).hexdigest()
    if state['database_identity'] is None:
        state['database_identity'] = current
    elif state['database_identity'] != current:
        raise ValueError('audit_identity_changed')
    attempts, visited = 1, []  # eligibility is itself one fresh metered snapshot
    exhausted = False
    # Only one old failed range per cycle. Remaining turns always visit domains.
    old_retry = deepcopy(state['retries'][0]) if state['retries'] else None
    while attempts + 2 <= PAGE_BUDGET and time.monotonic() < deadline:
        previous = deepcopy(state)
        retrying = old_retry is not None
        domain = old_retry['domain'] if retrying else DOMAINS[state['next_domain']]
        position = deepcopy(state['positions'][domain])
        job = deepcopy(old_retry['job']) if retrying else None
        if not retrying and not compatibility and domain == 'pending' and any(
                entry['domain'] == 'pending' and entry['job'].get('partition') for entry in state['retries']):
            job, following = pending_gap(position, state['retries'])
            if job is None:
                # This skip is authorized only by an already durable finding.
                # Unrecorded bounds keep the cursor, even while other domains run.
                attempts += 1
                state['positions'][domain] = following
                state['next_domain'] = (state['next_domain'] + 1) % len(DOMAINS)
                try:
                    _json(state, CHECKPOINT_LIMIT)
                except ValueError:
                    state.clear()
                    state.update(previous)
                    exhausted = True
                    break
                _save(parent, state)
                continue
        # Retry stale run observations from a new captured high-water.
        if retrying and domain == 'events' and old_retry.get('reason') == 'incomplete_run_changed':
            job['mark'].update(sequence=0, digest='0' * 64, cas=None)
            job['mark'].pop('replay', None)
            job['mark'].pop('closure', None)
        failure = None
        for _ in range(2):
            attempts += 1
            try:
                selected_job = None if job is not None and job.get('unlocated') else job
                options = dict(compatibility=True) if compatibility else {}
                job, following, rows = _page(root, org, domain, position, selected_job, deadline,
                                             state['database_identity'], **options)
                failure = None
                break
            except PageFailure as exc:
                job, failure = exc.job, exc.reason
            except (ValueError, sqlite3.Error, KeyError, TypeError):
                # A damaged key/layout/open may fail before a safe range can
                # be captured. Retain the domain, never fabricate a skip key.
                if domain == 'pending' and not compatibility:
                    job = (job if job is not None and job.get('partition') else
                           dict(kind=domain, partition=True, after=position['after'],
                                end=position['high'], high=position['high']))
                else:
                    job = dict(kind=domain, unlocated=True)
                failure = 'incomplete_page_unavailable'
        if job is not None and job.get('partition') and job.get('gap') and failure is None:
            following = (dict(after=following['after'], high=None) if following is not None else
                         dict(after=job['end'] or ['', ''], high=None))
        elif job is not None and job.get('partition'):
            job.pop('gap', None)
            if retrying:
                state['retries'].remove(old_retry)
            if failure is not None:
                recorded = False
                try:
                    _finding(root, org, domain, job, failure, deadline)
                    recorded = True
                    state['findings'] += 1
                except Exception:
                    pass
                children = split_pending(job) if recorded else [job]
                state['retries'].extend(dict(domain=domain, job=child, reason=failure, recorded=recorded)
                                        for child in children)
                rows = 0
            elif following is not None:
                state['retries'].append(dict(domain=domain, job=following, reason=None, recorded=True))
            # Intervals own the failed range. Ordinary sweeps visit their
            # complement, including newly arrived keys behind completed pages.
            following = position
        elif failure is not None:
            if failure == 'not_audited_compatibility':
                state.setdefault('not_audited_compatibility', {})[domain] = dict(
                    count=job['count'], after=job['after'], end=job['end'],
                    keys=job.get('keys', []), causes=job['causes'])
            # This durable write must precede cursor movement and checkpoint.
            # A failed sink leaves THIS cursor intact, but other domains still
            # get their turns. The queue explicitly retains unrecorded ranges.
            recorded = False
            # Exhaustion proves no integrity defect. Keep the exact unrecorded
            # retry/cursor custody, without emitting an integrity finding.
            if failure != 'incomplete_page_exhausted':
                try:
                    _finding(root, org, domain, job, failure, deadline)
                    recorded = True
                    state['findings'] += 1
                except Exception:
                    pass
            entry = dict(domain=domain, job=job, reason=failure, recorded=recorded)
            if not retrying and entry not in state['retries']:
                state['retries'].append(entry)
            elif retrying:
                state['retries'].remove(old_retry)
                state['retries'].append(dict(old_retry, reason=failure, recorded=recorded))
            following = skipped_position(domain, job) if recorded and not job.get('unlocated') else position
            rows = 0
        elif retrying:
            state['retries'].remove(old_retry)
            # A repaired long run keeps its own continuation in the retry ring;
            # never displace the ordinary run slots or replay its prefix.
            if domain == 'events' and 'mark' in job:
                for mark in following['marks']:
                    if mark['run'] == job['mark']['run']:
                        state['retries'].append(dict(domain=domain,
                            job=dict(job, mark=mark), reason=None, recorded=True))
        if not retrying:
            state['positions'][domain] = following
            state['next_domain'] = (state['next_domain'] + 1) % len(DOMAINS)
        state['pages'] += 1
        state['rows'] += rows
        state['coverage'][domain] += rows
        try:
            _json(state, CHECKPOINT_LIMIT)
        except ValueError:
            # Keep the last representable cursor AND every existing retry. The
            # unsaved range is still owned by its old cursor/parent interval.
            state.clear()
            state.update(previous)
            exhausted = True
            break
        _save(parent, state)
        visited.append(domain)
        old_retry = None
    return dict(outcome='incomplete', reason=('incomplete_retry_metadata_exhausted' if exhausted else None),
                attempted_pages=attempts, visited=visited,
                retry_ranges=len(state['retries']),
                unrecorded_ranges=sum(not entry.get('recorded', True) for entry in state['retries']),
                coverage=state['coverage'], remaining=list(REMAINING))


def run_cycle(request: dict, deadline: float) -> dict:
    """Fixed helper entry and future light-attach hook; never admission logic."""
    root, home, org = Path(request['root']), Path(request['home']), request['org']
    try:
        compatibility = not _eligible(root, deadline)
        path = _report_dir(home, runtime_key(Path(request['runtime_root'])), org, deadline)
        with directory(path, deadline) as parent:
            fd = os.open('logical.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                         0o600, dir_fd=parent)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid()):
                    raise ValueError('unsafe_logical_lock')
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                state = _load(parent)
                date = request.get('scheduled_date')
                if date is not None and state['scheduled_date'] is not None and state['scheduled_date'] >= date:
                    return dict(outcome='already_attempted')
                result = _cycle(root, org, parent, state, deadline, compatibility=compatibility)
                result['not_audited_compatibility'] = state.get('not_audited_compatibility', {})
                if date is not None:
                    state['scheduled_date'] = date
                try:
                    _json(state, CHECKPOINT_LIMIT)
                except ValueError:
                    return dict(result, reason='incomplete_retry_metadata_exhausted')
                _save(parent, state)
                return result
            finally:
                os.close(fd)
    except Exception:
        # No raw DB/JSON/output text and no exception diagnostics escape.
        return dict(outcome='incomplete', reason='logical_audit_unavailable')
