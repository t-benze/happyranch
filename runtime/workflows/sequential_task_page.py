"""One Task detail request. Selection and projection stay inside its rollback snapshot."""
from __future__ import annotations

import hashlib
import re
from contextlib import closing
from typing import Any, Literal

from runtime.workflows.sequential_contracts import Closed, DefinitionPin, GenericDefinitionPin, SettingsPin
from runtime.workflows.sequential_definition import parse_generic_start
from runtime.workflows.sequential_history import (
    SequentialHistory, _ReadBudget, _bytes, _parse, _require, _sql_budget, read_sequential_history,
)
from runtime.workflows.sequential_run_read_set import cancellation_read_set
from runtime.workflows.sequential_task_history import _replay
from runtime.workflows.sequential_task_summary import Presentation, present
from runtime.workflows.sequential_views import (
    GenericRunDetail, HistoricalRunDetail, ProjectionRefusal, TaskLink,
    _generic_detail, _generic_run_view, _page_cursor, _project, _run,
)


class Binding(Closed):
    run_id: str
    run_number: int
    display_id: str
    definition_id: str
    settings_id: str
    settings: SettingsPin
    tasks: tuple[TaskLink, ...]
    direct: TaskLink
    revision: str


class CurrentBinding(Binding):
    abi: Literal['@2']
    history_label: Literal['current_v2']
    definition: GenericDefinitionPin


class HistoricalBinding(Binding):
    abi: Literal['@1']
    history_label: Literal['historical_v1']
    definition: DefinitionPin


class Summary(Closed):
    binding: CurrentBinding | HistoricalBinding
    presentation: Presentation


class Summaries(Closed):
    format: Literal['task-workflow-summaries@1'] = 'task-workflow-summaries@1'
    org_slug: str
    task_id: str
    storage: Literal['absent', 'readable']
    entries: tuple[Summary, ...]
    next_cursor: str | None


class TaskHistory(Closed):
    format: Literal['task-workflow-history@1'] = 'task-workflow-history@1'
    org_slug: str
    task_id: str
    binding: CurrentBinding | HistoricalBinding
    history: GenericRunDetail | HistoricalRunDetail


def _revision(org, task, run, data, budget):
    """Order independent of query plans. Frame typed cells, including redacted BLOBs."""
    from runtime.workflows.sequential_refusals import latest

    header = _bytes([org.slug, task, run.model_dump(mode='json')])
    budget.reserve(4 * len(header) + 512)
    digest = hashlib.sha256(b'task-workflow@1\0' + header)
    for table, rows in sorted(data.items()):
        parts = []
        for row in rows:
            budget.step()
            if table == 'workflow_seq_runs':
                if row['id'] != run.id:
                    continue
                if row['engine_version'] == 2:
                    digest.update(_bytes(latest(org.db, row)))
            elif 'run_id' in row:
                if row['run_id'] != run.id:
                    continue
            elif table == 'workflow_seq_definitions':
                if row['id'] != run.definition_id:
                    continue
            elif table == 'workflow_seq_settings':
                if row['id'] != run.settings_id:
                    continue
            elif table == 'workflow_seq_settings_operations':
                if row['settings_id'] != run.settings_id:
                    continue
            elif table != 'workflow_seq_source_wait_sets':
                continue
            part = hashlib.sha256(table.encode('ascii') + b'\0')
            budget.reserve(256 + 64 * len(row))
            for key, value in sorted(row.items()):
                budget.step()
                part.update(key.encode('ascii') + b'\0')
                if type(value) is bytes:
                    part.update(b'b')
                    raw = value
                else:
                    part.update(b'j')
                    raw = _bytes(value)
                budget.reserve(len(raw))
                part.update(len(raw).to_bytes(8, 'big'))
                part.update(raw)
            parts.append(part.digest())
        budget.work(len(parts) * len(parts).bit_length())
        for part in sorted(parts):
            digest.update(part)
    return digest.hexdigest()


def _keys(conn, query, args, budget):
    result = []
    with closing(conn.execute(
            "SELECT CASE WHEN typeof(k)='text' AND length(CAST(k AS BLOB)) BETWEEN 1 AND 128 "
            "THEN k END FROM (" + query + " ORDER BY k LIMIT 33)", args)) as cursor:
        for (key,) in cursor:
            budget.candidate()
            _require(type(key) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}', key)
                     and (not result or result[-1] < key), 'identity_invalid')
            budget.reserve(512 + 4 * len(key))
            result.append(key)
    return result


def _summary_rows(data, keys, budget):
    """Partition already replayed rows once. Keep shared pins and wait sets intact."""
    budget.work(len(keys) * len(data))
    budget.reserve(len(keys) * (512 + 256 * len(data)))
    selected = {key: data.copy() for key in keys}
    for table, rows in data.items():
        if not rows:
            continue
        column = 'id' if table == 'workflow_seq_runs' else 'run_id'
        if column not in rows[0]:
            continue
        budget.work(len(rows))
        budget.reserve(32 * len(rows))
        for subset in selected.values():
            subset[table] = []
        for row in rows:
            subset = selected.get(row[column])
            if subset is not None:
                subset[table].append(row)
    return selected


class TaskPage:
    def __init__(self, org, task, after, selected, capture, budget):
        self.org, self.task, self.after, self.selected = org, task, after, selected
        self.capture, self.budget = capture, budget
        self.entries: list[Summary] = []
        self.opened: TaskHistory | None = None
        self.more = False
        self.size = 0
        # Opening already charged this same capture. Allow for closing it
        # again plus the fixed response reservation, wrapper and 2048-byte cursor.
        self.closing = budget.consumed + 4096 + 96 * 4096

    def keys(self, conn):
        # Independent of the replay closure. A selected sibling does not become
        # visible just because its source batch was required for verification.
        task = self.task
        op, bound = ('=', self.selected) if self.selected is not None else ('>', self.after)
        return _keys(conn, 'SELECT id AS k FROM workflow_seq_runs WHERE source_task_id=? AND id'+op+'? '
            'UNION ALL SELECT id AS k FROM workflow_seq_runs WHERE carrier_task_id=? AND id'+op+'? '
            'UNION ALL SELECT run_id AS k FROM workflow_seq_visits WHERE task_id=? AND run_id'+op+'?',
            (task, bound) * 3, self.budget)

    def room(self):
        # Key-only lookahead. Reserve half the original ledger as headroom
        # for an unseen dense row. The final exact reservation remains mandatory.
        return not self.entries or (len(self.entries) < 32 and
            self.budget.remaining_bytes - 96 * self.size - self.closing > 32 * 1048576)

    def pending(self, conn, layout, metadata, relation, owner):
        with _sql_budget(conn, self.budget):
            keys = self.keys(conn)
            if relation == 'seq_source_wait_set':
                _require(conn.execute('SELECT 1 FROM workflow_seq_source_memberships '
                    'WHERE wait_set_id=? LIMIT 1', (owner,)).fetchone() is not None,
                    'initiator_membership_missing')
                op, bound = ('=', self.selected) if self.selected is not None else ('>', self.after)
                members = _keys(conn, 'SELECT run_id AS k FROM workflow_seq_source_memberships '
                    'WHERE wait_set_id=? AND run_id'+op+'?', (owner, bound), self.budget)
                _require(members == keys, 'initiator_membership_missing')
        definitions = set()
        displayed = []
        for key in keys:
            if not self.room():
                self.more = True
                break
            own = _ReadBudget(deadline=self.budget.deadline)
            native = _ReadBudget(deadline=self.budget.deadline)
            with _sql_budget(conn, own):
                data, batch = cancellation_read_set(conn, metadata, own,
                    run_ids=frozenset((key,)), definition_ids=frozenset(), settings_ids=frozenset())
                _require([tuple(r.values()) for r in data['workflow_seq_schema_versions']] ==
                         [(layout.schema_version,)], 'schema_marker_invalid')
                compiled = _replay(conn, metadata, data, expected_org_slug=self.org.slug,
                    budget=own, schema_budget=native, run_batch=batch)
                definitions.update(compiled)
            with _sql_budget(conn, self.budget):
                self.add(conn, key, data, compiled)
            displayed.append(key)
        return SequentialHistory(layout, 'storage readable', tuple(sorted(definitions)), tuple(displayed))

    def classic(self, conn, data, compiled):
        with _sql_budget(conn, self.budget):
            keys = self.keys(conn)
            subsets = (_summary_rows(data, keys[:32], self.budget)
                       if keys and self.selected is None and len(data['workflow_seq_runs']) > 1 else None)
            for key in keys:
                if not self.room():
                    self.more = True
                    break
                self.add(conn, key, subsets[key] if subsets is not None else data, compiled)

    def add(self, conn, key, data, definitions):
        budget = self.budget
        budget.work(sum(len(data[table]) for table in (
            'workflow_seq_runs', 'workflow_seq_visits', 'workflow_seq_events')))
        row, = (r for r in data['workflow_seq_runs'] if r['id'] == key)
        compiled = definitions[row['definition_id']]
        events = [e for e in data['workflow_seq_events'] if e['run_id'] == key]
        generic = row['engine_version'] == 2
        if generic:
            visits = [v for v in data['workflow_seq_visits'] if v['run_id'] == key]
            budget.work(len(visits) * len(visits).bit_length())
            visits.sort(key=lambda v: v['ordinal'])
            start = _parse(row['start_bytes'], parse_generic_start, budget)
            run = _generic_run_view(conn, row, start, visits, events, budget)
        else:
            run, visits, start, compiled = _run(conn, row, self.capture, budget, compiled=compiled)
        direct, = (link for link in run.tasks if link.task_id == self.task)
        binding_type = CurrentBinding if generic else HistoricalBinding
        binding = binding_type(run_id=key, run_number=run.run_number, display_id=run.display_id,
            definition_id=run.definition_id, definition=run.definition, settings_id=run.settings_id,
            settings=run.settings, tasks=run.tasks, direct=direct, abi='@2' if generic else '@1',
            history_label='current_v2' if generic else 'historical_v1',
            revision=_revision(self.org, self.task, run, data, budget))
        if self.selected is None:
            entry = Summary(binding=binding, presentation=present(
                conn, data, row, run, compiled, start, visits, events, budget))
            raw = _bytes(entry.model_dump(mode='json'))
            budget.reserve(4 * len(raw) + 512)
            self.size += len(raw) + 1
            self.entries.append(entry)
            return
        _require(key == self.selected and self.opened is None, 'run_pin_invalid')
        if generic:
            history = _generic_detail(conn, self.org, row, start, run, visits, events, budget,
                                      verified=(data, compiled))
        else:
            complete = read_sequential_history(conn, expected_org_slug=self.org.slug, deadline=budget.deadline)
            history = HistoricalRunDetail(org_slug=self.org.slug, detail=_project(
                conn, self.org, 'run', key, self.capture, budget, complete))
        self.opened = TaskHistory(org_slug=self.org.slug, task_id=self.task, binding=binding, history=history)

    def result(self, history: SequentialHistory) -> TaskHistory | Summaries:
        if self.selected is not None:
            if self.opened is None:
                raise ProjectionRefusal('sequential_run_not_found', 404)
            return self.opened
        cursor = None
        if self.more:
            cursor = _page_cursor('task', self.org.slug, self.task, self.entries[-1].binding.run_id)
        return Summaries(org_slug=self.org.slug, task_id=self.task,
                         storage='readable' if history.layout.sequential else 'absent',
                         entries=tuple(self.entries), next_cursor=cursor)
