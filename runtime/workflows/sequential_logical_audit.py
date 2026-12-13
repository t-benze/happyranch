"""Bounded, read-only logical observations. No certificate or write authority.

Positions contain only keys, digests, counters and closed enum tags. Semantic
replay shares the complete reader's reducer and final projection predicates.
"""
from __future__ import annotations

from copy import deepcopy
from itertools import islice
import sqlite3

from runtime.workflows._read_exhaustion import exhausted
from runtime.workflows.sequential_history import (
    _ReadBudget, _bytes, _decode, _hashed, _pending_rows, _require, _sql_budget,
)
from runtime.workflows.sequential_run_read_set import use_run_read_set
from runtime.workflows.sequential_run_validation import _selected_layout, _selected_rows
from runtime.workflows.sequential_logical_inventory import INVENTORY_TABLES

PAGE_ROWS = 16
RUN_SLOTS = 4
BASE_ROW_DOMAINS = ('runs', 'visits', 'evidence', 'outputs', 'outbox',
               'assignments', 'controls', 'node_counters', 'inbox', 'pending',
               'consumption_receipts', 'consumed_notifications', 'settings', 'settings_operations')
SOURCE_DOMAINS = ('source_wait_sets', 'source_memberships', 'inbox_deliveries')
AUTHOR_DOMAINS = ('definitions', 'author_versions', 'author_operations', 'retirements')
ROW_DOMAINS = (*BASE_ROW_DOMAINS, *SOURCE_DOMAINS, *AUTHOR_DOMAINS)
DOMAINS = ('events', *BASE_ROW_DOMAINS, *INVENTORY_TABLES, *SOURCE_DOMAINS, *AUTHOR_DOMAINS)
REMAINING = ()


class PageFailure(ValueError):
    def __init__(self, job: dict, reason: str) -> None:
        super().__init__(reason)
        self.job = job
        self.reason = reason


def initial_position(domain: str) -> dict:
    return (dict(after=0, high=None, marks=[]) if domain == 'events' else
            dict(after=['', ''], high=None) if domain == 'pending' else
            dict(after=-1e19, high=None) if domain in (*INVENTORY_TABLES, *SOURCE_DOMAINS, *AUTHOR_DOMAINS) else dict(after=0, high=None))


def _range(conn: sqlite3.Connection, table: str, position: dict, budget: _ReadBudget) -> dict:
    if table == 'workflow_seq_pending':
        high = position['high']
        if high is None:
            last = conn.execute('SELECT length(CAST(initiator_task_id AS BLOB))+'
                'length(CAST(notification_id AS BLOB)),CASE WHEN length(CAST(initiator_task_id AS BLOB))+'
                'length(CAST(notification_id AS BLOB))<=? THEN initiator_task_id END,'
                'CASE WHEN length(CAST(initiator_task_id AS BLOB))+length(CAST(notification_id AS BLOB))<=? '
                'THEN notification_id END FROM workflow_seq_pending '
                'ORDER BY initiator_task_id DESC,notification_id DESC LIMIT 1',
                (budget.remaining_bytes, budget.remaining_bytes)).fetchone()
            if last is None:
                high = ['', '']
            else:
                budget.reserve(last[0])
                _require(all(type(value) is str for value in last[1:]), 'audit_pending_key')
                high = list(last[1:])
        selected = _pending_rows(conn, budget,
            where='(initiator_task_id,notification_id)>(?,?) AND (initiator_task_id,notification_id)<=(?,?)',
            args=(*position['after'], *high))
        try:
            keys = list(islice(selected, PAGE_ROWS))
        finally:
            selected.close()
        end = [keys[-1]['initiator_task_id'], keys[-1]['notification_id']] if keys else high
        return dict(after=position['after'], end=end, high=high, count=len(keys))
    high = position['high']
    if high is None:
        high = conn.execute('SELECT coalesce(max(rowid),0) FROM ' + table).fetchone()[0]
    keys = [row[0] for row in conn.execute('SELECT rowid FROM ' + table +
        ' WHERE rowid>? AND rowid<=? ORDER BY rowid LIMIT ?', (position['after'], high, PAGE_ROWS))]
    return dict(after=position['after'], end=keys[-1] if keys else high, high=high, count=len(keys))


def _rows(conn: sqlite3.Connection, metadata: dict, table: str, job: dict,
          budget: _ReadBudget) -> list[dict]:
    if table == 'workflow_seq_pending':
        return list(_selected_rows(conn, table, metadata[table], budget,
            columns=tuple(row[1] for row in metadata[table]),
            where='(initiator_task_id,notification_id)>(?,?) AND (initiator_task_id,notification_id)<=(?,?)',
            args=(*job['after'], *job['end'])))
    return list(_selected_rows(conn, table, metadata[table], budget,
        columns=tuple(row[1] for row in metadata[table]),
        where='rowid>? AND rowid<=?', args=(job['after'], job['end'])))


def _foreign_keys(conn: sqlite3.Connection, table: str, row: dict, budget: _ReadBudget) -> None:
    groups: dict[int, list[tuple]] = {}
    for key in conn.execute('PRAGMA foreign_key_list(' + table + ')'):
        groups.setdefault(key[0], []).append(key)
    for keys in groups.values():
        budget.step()
        values = tuple(row[key[3]] for key in keys)
        if any(value is None for value in values):
            continue
        target = keys[0][2]
        # Tables/columns come only from the exact recognized schema.
        where = ' AND '.join(key[4] + '=?' for key in keys)
        _require(conn.execute('SELECT 1 FROM ' + target + ' WHERE ' + where + ' LIMIT 1',
                             values).fetchone() is not None, 'audit_foreign_key')


def _row(conn: sqlite3.Connection, domain: str, row: dict, budget: _ReadBudget) -> None:
    table = 'workflow_seq_' + domain
    _foreign_keys(conn, table, row, budget)
    for name, value in row.items():
        if name.endswith('_digest') and name[:-7] + '_bytes' in row and value is not None:
            _hashed(row[name[:-7] + '_bytes'], value)
    if domain == 'runs':
        _require(row['engine_version'] == 2 and row['cas'] == row['event_count'] - 1,
                 'audit_run_projection')
        # Exact ordinal probes detect missing visits, without COUNT/history scans.
        for ordinal in range(1, row['visit_count'] + 1):
            budget.step()
            _require(conn.execute('SELECT 1 FROM workflow_seq_visits WHERE run_id=? AND ordinal=?',
                (row['id'], ordinal)).fetchone() is not None, 'audit_visit_missing')
    elif domain == 'visits':
        from runtime.workflows.sequential_run_validation import generic_selection
        generic_selection(row, budget)
        run = conn.execute('SELECT visit_count,active_visit_id FROM workflow_seq_runs WHERE id=?',
                           (row['run_id'],)).fetchone()
        _require(run is not None and row['ordinal'] <= run[0]
                 and bool(row['selected']) == (row['id'] == run[1]), 'audit_visit_projection')
        assignment = conn.execute('SELECT node_id,generation,principal FROM workflow_seq_assignments '
            'WHERE id=? AND run_id=?', (row['assignment_id'], row['run_id'])).fetchone()
        _require(assignment == (row['node_id'], row['assignment_generation'], row['principal']),
                 'audit_visit_assignment')
        _require(conn.execute("SELECT 1 FROM workflow_seq_outbox WHERE run_id=? AND visit_id=? "
            "AND kind='visit_queued' LIMIT 1", (row['run_id'], row['id'])).fetchone() is not None,
            'audit_visit_notification')
    elif domain in ('inbox', 'pending'):
        key = row['initiator_task_id'], row['notification_id']
        consumed = conn.execute('SELECT 1 FROM workflow_seq_consumed_notifications '
            'WHERE initiator_task_id=? AND notification_id=?', key).fetchone() is not None
        pending = conn.execute('SELECT 1 FROM workflow_seq_pending '
            'WHERE initiator_task_id=? AND notification_id=?', key).fetchone() is not None
        inbox = conn.execute('SELECT 1 FROM workflow_seq_inbox '
            'WHERE initiator_task_id=? AND notification_id=?', key).fetchone() is not None
        _require((pending == (not consumed)) if domain == 'inbox' else (inbox and not consumed),
                 'audit_pending_missing' if domain == 'inbox' else 'audit_pending_extra')
    elif domain == 'outbox':
        body = _decode(_hashed(row['notification_bytes'], row['notification_digest']), budget)
        _require(body == dict(format='workflow-sequential-notification-storage@1',
            notification_id=row['id'], event_id=row['event_id'], run_id=row['run_id'],
            visit_id=row['visit_id'], task_id=row['task_id'], kind=row['kind']), 'audit_outbox_payload')


def _events(conn: sqlite3.Connection, metadata: dict, position: dict,
            budget: _ReadBudget, job: dict | None) -> tuple[dict, dict, int]:
    position = deepcopy(position)
    if job is None:
        high = position['high']
        if high is None:
            high = conn.execute('SELECT coalesce(max(rowid),0) FROM workflow_seq_runs').fetchone()[0]
            position['high'] = high
        # At most four active runs; a busy/failed run leaves the slots. New runs
        # fill one slot per turn, and every page rotates its selected run.
        if len(position['marks']) < RUN_SLOTS:
            key = conn.execute('SELECT rowid,cas,event_count FROM workflow_seq_runs '
                'WHERE rowid>? AND rowid<=? ORDER BY rowid LIMIT 1', (position['after'], high)).fetchone()
            if key is not None:
                position['after'] = key[0]
                position['marks'].append(dict(run=key[0], cas=key[1], high=key[2], sequence=0, digest='0' * 64))
            else:
                position['after'] = high
        if not position['marks']:
            return dict(kind='events', empty=True), initial_position('events'), 0
        mark = position['marks'].pop(0)
        job = dict(kind='events', mark=deepcopy(mark), position=deepcopy(position))
    else:
        position = deepcopy(job['position'])
        mark = deepcopy(job['mark'])
    if mark['sequence'] and 'replay' not in mark:
        # A 4a chain-only checkpoint has no semantic coverage to inherit.
        mark.update(sequence=0, digest='0' * 64)
        job['mark'] = deepcopy(mark)
    try:
        run_rows = list(_selected_rows(conn, 'workflow_seq_runs', metadata['workflow_seq_runs'],
            budget, columns=tuple(row[1] for row in metadata['workflow_seq_runs']),
            where='rowid=?', args=(mark['run'],)))
        _require(len(run_rows) == 1, 'audit_run_missing')
        run = run_rows[0]
        if mark['cas'] is None:
            mark.update(cas=run['cas'], high=run['event_count'])
        if (run['cas'], run['event_count']) != (mark['cas'], mark['high']):
            raise PageFailure(job, 'incomplete_run_changed')
        rows = list(_selected_rows(conn, 'workflow_seq_events', metadata['workflow_seq_events'], budget,
            columns=tuple(row[1] for row in metadata['workflow_seq_events']),
            where='run_id=? AND sequence>? AND sequence<=?',
            args=(run['id'], mark['sequence'], min(mark['high'], mark['sequence'] + PAGE_ROWS))))
        rows.sort(key=lambda event: event['sequence'])
        for event in rows:
            budget.step()
            body = _decode(_hashed(event['event_bytes'], event['event_digest']), budget)
            _require(event['sequence'] == mark['sequence'] + 1 and event['prior_digest'] == mark['digest']
                and body['format'] == 'workflow-sequential-storage-event@2'
                and body['run_id'] == run['id'] and body['sequence'] == event['sequence']
                and body['kind'] == event['kind'] and body['operation_key'] == event['operation_key']
                and body['prior_digest'] == mark['digest'] and _bytes(body) == event['event_bytes'],
                'audit_event_chain')
            _foreign_keys(conn, 'workflow_seq_events', event, budget)
            mark.update(sequence=event['sequence'], digest=event['event_digest'])
        _require(bool(rows) or mark['sequence'] == mark['high'], 'audit_event_gap')
        if mark['sequence'] == mark['high']:
            _require(rows and rows[-1]['id'] == run['last_event_id']
                and run['cas'] == mark['high'] - 1, 'audit_event_projection')
        from runtime.workflows.sequential_logical_replay import replay_page
        try:
            mark = replay_page(conn, metadata, run, rows, mark, budget,
                               complete=mark['sequence'] == mark['high'])
        except PageFailure as exc:
            raise PageFailure(job, exc.reason) from None
        if mark['sequence'] != mark['high']:
            position['marks'].append(mark)
        if position['after'] == position['high'] and not position['marks']:
            position = initial_position('events')
        return job, position, len(rows)
    except PageFailure:
        raise
    except (ValueError, sqlite3.Error, KeyError, TypeError) as exc:
        # SQL's causal link is attached by the enclosing _sql_budget on exit.
        if exhausted(exc) or budget._sql_exhaustion is not None:
            raise PageFailure(job, 'incomplete_page_exhausted') from None
        raise PageFailure(job, 'logical_page_invalid') from None


def _pending_partition_rows(conn: sqlite3.Connection, job: dict, budget: _ReadBudget) -> tuple[dict, dict | None, int]:
    # Acquisition is bounded by keys, not by a maximum key read from damaged data.
    where = '(initiator_task_id,notification_id)>(?,?)'
    args = tuple(job['after'])
    if job['end'] is not None:
        where += ' AND (initiator_task_id,notification_id)<=(?,?)'
        args += tuple(job['end'])
    selected = _pending_rows(conn, budget, where=where, args=args)
    try:
        rows = list(islice(selected, PAGE_ROWS))
    finally:
        selected.close()
    for row in rows:
        _row(conn, 'pending', row, budget)
    following = (dict(job, after=[rows[-1]['initiator_task_id'], rows[-1]['notification_id']])
                 if rows else None)
    return job, following, len(rows)


def pending_partition_page(conn: sqlite3.Connection, job: dict) -> tuple[dict, dict | None, int]:
    """Same eligibility/RO boundary as check_page; only eligible pending intervals."""
    _require(conn.in_transaction and conn.execute('PRAGMA query_only').fetchone() == (1,),
             'audit_requires_read_only_snapshot')
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        metadata = _selected_layout(conn, budget)
        if not use_run_read_set(conn, 'workflow_seq_pending' in metadata, budget):
            raise ValueError('audit_compatibility')
        try:
            return _pending_partition_rows(conn, job, budget)
        except (ValueError, sqlite3.Error, KeyError, TypeError):
            raise PageFailure(job, 'incomplete_pending_interval') from None


def check_page(conn: sqlite3.Connection, org: str, domain: str, position: dict,
               job: dict | None = None) -> tuple[dict, dict, int]:
    """Caller supplies one fresh RO snapshot. Every invocation has a fresh meter."""
    _require(conn.in_transaction and conn.execute('PRAGMA query_only').fetchone() == (1,),
             'audit_requires_read_only_snapshot')
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        metadata = _selected_layout(conn, budget)
        if not use_run_read_set(conn, 'workflow_seq_pending' in metadata, budget):
            raise ValueError('audit_compatibility')
        if domain == 'events':
            return _events(conn, metadata, position, budget, job)
        _require(domain in ROW_DOMAINS, 'audit_domain')
        table = 'workflow_seq_' + domain
        if domain in AUTHOR_DOMAINS and table not in metadata:
            _require(job is None and domain != 'definitions', 'audit_range_changed')
            return dict(kind=domain, count=0, after=0, end=0, high=0), initial_position(domain), 0
        if job is None:
            job = dict(kind=domain, **_range(conn, table, position, budget))
        try:
            rows = _rows(conn, metadata, table, job, budget)
            _require(len(rows) == job['count'], 'audit_range_changed')
            for row in rows:
                if domain == 'runs':
                    _require(row['org_slug'] == org, 'audit_org_conflict')
                _row(conn, domain, row, budget)
                if domain in AUTHOR_DOMAINS:
                    from runtime.workflows.sequential_authoring import audit_record
                    # Page rows stay charged. Each linked graph is discarded
                    # before the next row, under the same SQL cap and deadline.
                    with budget.startup_accounting(), budget.record():
                        audit_record(conn, org, domain, row, budget)
                elif domain in ('consumption_receipts', 'consumed_notifications'):
                    from runtime.workflows.sequential_logical_relations import receipt_row
                    receipt_row(conn, metadata, org, domain, row, budget)
                elif domain in ('settings', 'settings_operations'):
                    from runtime.workflows.sequential_logical_relations import settings_row
                    with budget.startup_accounting(), budget.record():
                        settings_row(conn, metadata, org, domain, row, budget)
                elif domain in ('runs', 'source_wait_sets', 'source_memberships'):
                    from runtime.workflows.sequential_logical_relations import source_row
                    source_row(conn, metadata, org, domain, row, budget)
                elif domain == 'inbox_deliveries':
                    from runtime.workflows.sequential_logical_relations import delivery_row
                    delivery_row(conn, metadata, org, row, budget)
            next_position = (initial_position(domain) if job['end'] == job['high'] else
                             dict(after=job['end'], high=job['high']))
            return job, next_position, len(rows)
        except (ValueError, sqlite3.Error, KeyError, TypeError) as exc:
            # Keep this captured range in the existing incomplete retry path.
            if exhausted(exc) or budget._sql_exhaustion is not None:
                raise PageFailure(job, 'incomplete_page_exhausted') from None
            raise PageFailure(job, 'logical_page_invalid') from None


def skipped_position(domain: str, job: dict) -> dict:
    """Only called AFTER the unresolved range's durable finding is committed."""
    if domain == 'events':
        return deepcopy(job['position'])
    return (initial_position(domain) if job['end'] == job['high'] else
            dict(after=job['end'], high=job['high']))
