"""Read-only targeted task selection for an atomic engine-2 family cancel."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from runtime.infrastructure.workflow_schema import _structure_cells
from runtime.infrastructure.workflow_task_ownership import selected_owner
from runtime.models import BlockKind, TaskStatus
from runtime.workflows.coding_source_history import _TASK_COLUMNS, _TASK_TYPES
from runtime.workflows.sequential_cancel import _check, _closure, _KINDS, _TERMINAL
from runtime.workflows.sequential_engine import _engine_rows
from runtime.workflows.sequential_history import _ReadBudget, read_sequential_layout
from runtime.workflows.sequential_mixed_history import MixedTaskHistory, _rows


@contextmanager
def planning_scope(conn: sqlite3.Connection, budget: _ReadBudget) -> Iterator[None]:
    """Pin planning without copying or re-reading unrelated workflow tables."""
    _check(conn.in_transaction and conn.execute('PRAGMA query_only').fetchone()[0] == 0)
    changes = conn.total_changes
    cookies = tuple(conn.execute(sql).fetchone()[0] for sql in (
        'PRAGMA main.schema_version', 'PRAGMA temp.schema_version'))
    conn.execute('SAVEPOINT workflow_seq_targeted_lookup')
    try:
        conn.execute('PRAGMA query_only=ON')
        yield
        budget.check()
        _check(conn.in_transaction and conn.total_changes == changes
            and conn.execute('PRAGMA query_only').fetchone()[0] == 1
            and cookies == tuple(conn.execute(sql).fetchone()[0] for sql in (
                'PRAGMA main.schema_version', 'PRAGMA temp.schema_version')))
        conn.execute('RELEASE SAVEPOINT workflow_seq_targeted_lookup')
    finally:
        conn.execute('PRAGMA query_only=OFF')


@dataclass
class CancelSelection:
    tasks: dict[str, dict]
    runs: dict[str, dict]
    history: MixedTaskHistory
    roots: dict[str, str]


def select_cancel(conn: sqlite3.Connection, *, org_slug: str, task_id: str,
                  cascade: bool, budget: _ReadBudget) -> CancelSelection | None:
    """None selects compatibility positively, never as recovery from refusal.

    Lightweight descendant observations carry dependency/terminal predicates.
    Only selected tasks and necessary ancestors acquire full native rows. A
    shared source is an identity dependency, never an implicit downward seed.
    """
    layout = read_sequential_layout(conn, deadline=budget.deadline)
    if not (layout.sequential and layout.schema_version == 2 and layout.ownership == 2
            and layout.document == 'J' and layout.coding):
        return None
    nodes, bindings, runs, roots, native = {}, {}, {}, {}, {}
    compatible = False

    def owner(key: str) -> tuple[str, str | None, str | None]:
        nonlocal compatible
        if key not in bindings:
            budget.step()
            # The binding view's Coding-source branch joins children of this
            # task. With no retained run it is provably empty; excluding that
            # branch avoids walking unrelated ordinary siblings of an ancestor.
            # Keep the original authenticator for every other case, including
            # malformed marks and any actual or possible retained binding.
            marks = _rows(conn, 'workflow_task_ownership',
                ('org_slug', 'version', 'kind', 'owner_id'),
                (('text',), ('integer',), ('text',), ('text', 'null')), budget,
                where='task_id=?', args=(key,), maximum=1)
            ordinary = marks == [(org_slug, 1, 'legacy', None)]
            if ordinary and conn.execute('SELECT 1 FROM workflow_coding_runs LIMIT 1').fetchone() is None and \
                    conn.execute("SELECT 1 FROM workflow_task_owner_bindings WHERE task_id=? "
                        "AND relation!='coding_source_waiting' LIMIT 1", (key,)).fetchone() is None:
                kind, identity = 'legacy', None
            else:
                # Bound every binding cell before the existing scalar
                # authenticator re-reads it in this same read-only snapshot.
                found = _structure_cells(conn,
                    'SELECT row_number() OVER (ORDER BY relation,owner_id,instance_id) AS ordinal,'
                    'relation,owner_id,instance_id FROM workflow_task_owner_bindings WHERE task_id=? LIMIT 5',
                    ('relation', 'owner_id', 'instance_id'), ('ordinal',), budget, (key,))
                _check(len(found) <= 3)
                kind, identity, _ = selected_owner(conn, key, org_slug)
            instance = None
            if kind in ('seq_carrier', 'seq_source_waiting', 'seq_visit'):
                if kind == 'seq_visit':
                    visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (identity,),
                        omit=('result_bytes', 'verified_checks_bytes'))
                    _check(len(visits) == 1 and visits[0]['task_id'] == key)
                    instance = visits[0]['run_id']
                else:
                    instance = identity
                if instance not in runs:
                    found = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (instance,))
                    _check(len(found) == 1 and found[0]['org_slug'] == org_slug)
                    runs[instance] = found[0]
                compatible |= runs[instance].get('engine_version', 1) != 2
            elif kind != 'legacy' and kind != 'seq_source_wait_set':
                compatible = True
            bindings[key] = (kind, identity, instance)
        return bindings[key]

    def full(key: str) -> dict:
        if key not in native:
            found = _rows(conn, 'tasks', _TASK_COLUMNS, _TASK_TYPES, budget,
                where='id=?', args=(key,), maximum=1)
            _check(len(found) == 1)
            native[key] = dict(zip(_TASK_COLUMNS, found[0], strict=True))
            TaskStatus(native[key]['status'])
            if native[key]['block_kind'] is not None:
                BlockKind(native[key]['block_kind'])
            owner(key)
        return native[key]

    def ancestry(key: str) -> str:
        path = set()
        current = key
        while current not in roots:
            budget.step()
            _check(current not in path)
            path.add(current)
            parent = full(current)['parent_task_id']
            if parent is None:
                root = current
                break
            current = parent
        else:
            root = roots[current]
        for member in path:
            roots[member] = root
        return root

    def discover(key: str) -> None:
        if key in nodes:
            return
        found = _closure(conn, key, budget, maximum=None)
        for member, row in found.items():
            budget.step()
            if member in nodes:
                _check(nodes[member] == row)
            nodes[member] = row
            owner(member)

    discover(task_id)
    # Family expansion can introduce carriers/sibling visits above the original
    # seed. Discover their descendants too before applying point-stop rules.
    expanded = set()
    while True:
        pending = {bindings[key][2] for key in nodes if bindings[key][2] is not None} - expanded
        sources = [key for key, binding in list(bindings.items())
            if binding[0] == 'seq_source_wait_set' and key in nodes and key not in expanded]
        if not pending and not sources:
            break
        if compatible:
            return None
        for source in sources:
            expanded.add(source)
            for run in _engine_rows(conn, 'workflow_seq_runs', budget, 'source_task_id=?', (source,)):
                members = _engine_rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run['id'],))
                _check(len(members) == 1 and members[0]['wait_set_id'] == bindings[source][1]
                    and (members[0]['source_task_id'], members[0]['source_result_id'], members[0]['start_operation_key'])
                    == (source, run['source_result_id'], run['start_operation_key']))
                discover(run['carrier_task_id'])
        for run_id in pending:
            expanded.add(run_id)
            run = runs[run_id]
            ancestry(run['source_task_id'])
            discover(run['carrier_task_id'])
            visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'run_id=?', (run_id,),
                omit=('result_bytes', 'verified_checks_bytes'))
            _check(bool(visits))
            for visit in visits:
                discover(visit['task_id'])
                _check(owner(visit['task_id']) == ('seq_visit', visit['id'], run_id))
            _check(owner(run['carrier_task_id']) == ('seq_carrier', run_id, run_id))
    if compatible:
        return None
    children, families, dependencies = {}, {}, set()
    for key, task in nodes.items():
        budget.step()
        ancestry(key)
        children.setdefault(task['parent_task_id'], []).append(key)
        kind, _, instance = owner(key)
        if instance is not None:
            families.setdefault(instance, set()).add(key)
        if kind in _KINDS:
            parent = task['parent_task_id']
            while parent is not None and parent not in dependencies:
                budget.step()
                dependencies.add(parent)
                parent = full(parent)['parent_task_id']
    if compatible:
        return None
    _check(cascade or owner(task_id)[0] in _KINDS or task_id not in dependencies)
    pending, selected, selected_runs, retaining, expanded_runs = [task_id], {}, set(), set(), set()
    while pending:
        budget.step()
        key = pending.pop()
        if key in selected:
            continue
        task = nodes[key]
        _check(key not in retaining or task['status'] in _TERMINAL)
        selected[key] = full(key)
        kind, _, instance = owner(key)
        if kind == 'seq_source_wait_set':
            pending.extend(child for child in children.get(key, ()) if owner(child)[0] == 'seq_carrier')
        if instance is not None:
            if instance not in expanded_runs:
                _check(key not in retaining or all(nodes[member]['status'] in _TERMINAL
                    for member in families[instance]))
                expanded_runs.add(instance)
                pending.extend(families[instance])
            selected_runs.add(instance)
        if cascade:
            if task['status'] not in _TERMINAL:
                pending.extend(children.get(key, ()))
            elif kind == 'seq_source_wait_set':
                pending.extend(child for child in children.get(key, ()) if owner(child)[0] == 'seq_carrier')
            elif key in dependencies:
                for child in children.get(key, ()):
                    budget.step()
                    if child in dependencies or owner(child)[2] is not None:
                        _check(nodes[child]['status'] in _TERMINAL)
                        retaining.add(child)
                        pending.append(child)
    if not cascade:
        for key, task in nodes.items():
            if key in selected or task['status'] in _TERMINAL:
                continue
            parent = task['parent_task_id']
            while parent is not None and parent not in selected:
                budget.step()
                parent = full(parent)['parent_task_id']
            _check(parent is None)
    selected_roots = {key: ancestry(key) for key in selected}
    # Selected native callback metadata still belongs to the affected closure.
    # Keep its existing discriminator, including exact saved Start recognition;
    # removing the whole-family reader must not hide retained markers here.
    from runtime.infrastructure.workflow_coding_schema import _coding_metadata_candidate, _refuse_coding_metadata
    for key in selected:
        callbacks = _rows(conn, 'task_results', ('id', 'decision_json'),
            (('integer',), ('text', 'null')), budget, where='task_id=?', args=(key,))
        for result_id, raw in callbacks:
            if not _coding_metadata_candidate(raw, location='task_results.decision_json'):
                continue
            source_runs = _engine_rows(conn, 'workflow_seq_runs', budget,
                'source_task_id=? AND source_result_id=?', (key, result_id))
            data = {'workflow_seq_runs': source_runs}
            for table, column in (('workflow_seq_definitions', 'definition_id'),
                                  ('workflow_seq_settings', 'settings_id')):
                data[table] = [row for identity in sorted({run[column] for run in source_runs})
                    for row in _engine_rows(conn, table, budget, 'id=?', (identity,))]
            data['workflow_seq_source_memberships'] = [row for run in source_runs
                for row in _engine_rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run['id'],))]
            _refuse_coding_metadata(raw, location='task_results.decision_json', budget=budget,
                result_id=result_id, sequential=data)
    history = MixedTaskHistory(task_id, tuple(sorted(set(selected_roots.values()))), _TASK_COLUMNS,
        tuple(tuple(selected[key][column] for column in _TASK_COLUMNS) for key in sorted(selected)),
        tuple((key, *bindings[key]) for key in sorted(selected)), (), ())
    return CancelSelection(selected, {key: runs[key] for key in selected_runs}, history, selected_roots)
