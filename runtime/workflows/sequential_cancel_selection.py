"""Read-only targeted task selection for an atomic engine-2 family cancel."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import InitVar, dataclass, field
from types import MappingProxyType

from runtime.infrastructure.workflow_schema import _structure_cells
from runtime.infrastructure.workflow_task_ownership import selected_binding_predicate, selected_owner
from runtime.models import BlockKind, TaskStatus
from runtime.workflows._read_exhaustion import ReadExhaustion
from runtime.workflows.coding_source_history import _TASK_COLUMNS, _TASK_TYPES
from runtime.workflows.sequential_cancel import _check, _closure, _KINDS, _TERMINAL
from runtime.workflows.sequential_engine import _engine_rows
from runtime.workflows.sequential_history import _ReadBudget, read_sequential_layout
from runtime.workflows.sequential_mixed_history import MixedTaskHistory, _rows
from runtime.workflows.sequential_refusals import HistoryRefusal
from runtime.workflows.sequential_source_questions import unfinished_keys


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
    pins: InitVar[CancelPins]

    def __post_init__(self, pins: CancelPins) -> None:
        # Acquisition state is not part of the serializable selection value.
        self.pin_acquisition = pins


@dataclass
class CancelPins:
    """Immutable definition acquisitions on one cancel's planning ledger."""

    conn: sqlite3.Connection
    budget: _ReadBudget
    changes: int
    identities: dict[str, tuple] = field(default_factory=dict)
    definitions: dict[tuple, tuple[Mapping, ...]] = field(default_factory=dict)
    compiled: dict[tuple, object] = field(default_factory=dict)

    def check(self, conn: sqlite3.Connection, budget: _ReadBudget) -> None:
        budget.check()
        _check(conn is self.conn and budget is self.budget and conn.in_transaction
            and conn.total_changes == self.changes
            and conn.execute('PRAGMA query_only').fetchone()[0] == 1)

    def acquire(self, identity: str) -> tuple[Mapping, ...]:
        self.check(self.conn, self.budget)
        self.budget.step()
        if identity not in self.identities:
            rows = _engine_rows(self.conn, 'workflow_seq_definitions', self.budget, 'id=?', (identity,))
            if not rows:
                return ()  # Keep the caller's original missing-pin refusal.
            _check(len(rows) == 1 and rows[0]['id'] == identity)
            self.budget.reserve(512 + 64 * len(rows[0]) + 2 * len(identity.encode('utf8')))
            key = tuple(rows[0][column] for column in ('id', 'identity', 'version', 'definition_digest',
                'source_digest', 'compiler_pin', 'validator_pin', 'interpreter_pin', 'capability_pin'))
            self.identities[identity] = key
            self.definitions[key] = (MappingProxyType(rows[0]),)
        return self.definitions[self.identities[identity]]

    def compile(self, row: Mapping, *, multiplier: int = 48) -> object:
        from runtime.workflows.sequential_definition import compile_generic_definition

        self.check(self.conn, self.budget)
        self.budget.step()
        key = self.identities.get(row['id'])
        _check(key is not None and row == self.definitions[key][0])
        if key not in self.compiled:
            self.budget.reserve(512 + 32 * len(key))
            self.budget.reserve(multiplier * len(row['definition_bytes']) + 512)
            self.compiled[key] = compile_generic_definition(row['definition_bytes'], source_digest=row['source_digest'])
        return self.compiled[key]


@dataclass
class CancelRead:
    """Shared keyed ownership/native/ancestry reads, on the caller's ledger."""

    conn: sqlite3.Connection
    org_slug: str
    budget: _ReadBudget
    bindings: dict = field(default_factory=dict)
    runs: dict = field(default_factory=dict)
    roots: dict = field(default_factory=dict)
    native: dict = field(default_factory=dict)
    compatible: bool = False

    def owner(self, key: str) -> tuple[str, str | None, str | None]:
        if key not in self.bindings:
            self.budget.step()
            # The binding view's Coding-source branch joins children of this
            # task. With no retained run it is provably empty; excluding that
            # branch avoids walking unrelated ordinary siblings of an ancestor.
            # Keep the original authenticator for every other case, including
            # malformed marks and any actual or possible retained binding.
            marks = _rows(self.conn, 'workflow_task_ownership',
                ('org_slug', 'version', 'kind', 'owner_id'),
                (('text',), ('integer',), ('text',), ('text', 'null')), self.budget,
                where='task_id=?', args=(key,), maximum=1)
            ordinary = marks == [(self.org_slug, 1, 'legacy', None)]
            if ordinary and self.conn.execute('SELECT 1 FROM workflow_coding_runs LIMIT 1').fetchone() is None and \
                    self.conn.execute("SELECT 1 FROM workflow_task_owner_bindings WHERE task_id=? "
                        "AND relation!='coding_source_waiting' LIMIT 1", (key,)).fetchone() is None:
                kind, identity = 'legacy', None
            else:
                # Bound every binding cell before the existing scalar
                # authenticator re-reads it in this same read-only snapshot.
                predicate = selected_binding_predicate(self.conn)
                found = _structure_cells(self.conn,
                    'SELECT row_number() OVER (ORDER BY relation,owner_id,instance_id) AS ordinal,'
                    'relation,owner_id,instance_id FROM workflow_task_owner_bindings WHERE ' + predicate + ' LIMIT 5',
                    ('relation', 'owner_id', 'instance_id'), ('ordinal',), self.budget, (key,))
                _check(len(found) <= 3)
                kind, identity, _ = selected_owner(self.conn, key, self.org_slug, targeted=True)
            instance = None
            if kind in ('seq_carrier', 'seq_source_waiting', 'seq_visit'):
                if kind == 'seq_visit':
                    visits = _engine_rows(self.conn, 'workflow_seq_visits', self.budget, 'id=?', (identity,),
                        omit=('result_bytes', 'verified_checks_bytes'))
                    _check(len(visits) == 1 and visits[0]['task_id'] == key)
                    instance = visits[0]['run_id']
                else:
                    instance = identity
                if instance not in self.runs:
                    found = _engine_rows(self.conn, 'workflow_seq_runs', self.budget, 'id=?', (instance,))
                    _check(len(found) == 1 and found[0]['org_slug'] == self.org_slug)
                    self.runs[instance] = found[0]
                self.compatible |= self.runs[instance].get('engine_version', 1) != 2
            elif kind != 'legacy' and kind != 'seq_source_wait_set':
                self.compatible = True
            self.bindings[key] = (kind, identity, instance)
        return self.bindings[key]

    def full(self, key: str) -> dict:
        if key not in self.native:
            found = _rows(self.conn, 'tasks', _TASK_COLUMNS, _TASK_TYPES, self.budget,
                where='id=?', args=(key,), maximum=1)
            _check(len(found) == 1)
            self.native[key] = dict(zip(_TASK_COLUMNS, found[0], strict=True))
            TaskStatus(self.native[key]['status'])
            if self.native[key]['block_kind'] is not None:
                BlockKind(self.native[key]['block_kind'])
            self.owner(key)
        return self.native[key]

    def ancestry(self, key: str) -> str:
        path = set()
        current = key
        while current not in self.roots:
            self.budget.step()
            _check(current not in path)
            path.add(current)
            parent = self.full(current)['parent_task_id']
            if parent is None:
                root = current
                break
            current = parent
        else:
            root = self.roots[current]
        for member in path:
            self.roots[member] = root
        return root


def select_original(conn: sqlite3.Connection, *, org_slug: str, task_id: str,
                    budget: _ReadBudget) -> MixedTaskHistory | None:
    """Authenticate one original and its real ancestry, without family closure.

    Compatibility is selected from layout/ownership, never a caught refusal.
    The capture owner must also retain an earlier compatibility-path choice.
    """
    # Exact canonical recognition precedes selection. F+Coding has the same
    # native/sequential and Coding relations; its view omits draft intents.
    # Other owner kinds still select the complete reader below.
    layout = read_sequential_layout(conn, deadline=budget.deadline)
    if not (layout.sequential and layout.schema_version == 2 and layout.ownership == 2
            and layout.document in ('F', 'J') and layout.coding
            and (layout.document == 'J' or layout.owner_indexed)):
        return None
    reader = CancelRead(conn, org_slug, budget)
    reader.full(task_id)
    kind, _, run_id = reader.owner(task_id)
    if reader.compatible:
        return None
    _check(kind in ('seq_source_waiting', 'seq_visit') and run_id in reader.runs)
    run = reader.runs[run_id]
    root = reader.ancestry(task_id)
    _check(reader.ancestry(run['source_task_id']) == root
        and reader.ancestry(run['carrier_task_id']) == root)
    _check(reader.owner(run['carrier_task_id']) == ('seq_carrier', run_id, run_id))
    source_kind, source_owner, _ = reader.owner(run['source_task_id'])
    if source_kind == 'seq_source_wait_set':
        members = _engine_rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run_id,))
        _check(len(members) == 1 and (members[0]['wait_set_id'], members[0]['source_task_id'],
            members[0]['source_result_id'], members[0]['start_operation_key']) ==
            (source_owner, run['source_task_id'], run['source_result_id'], run['start_operation_key']))
    else:
        _check((source_kind, source_owner) == ('seq_source_waiting', run_id))
    if reader.compatible:
        return None
    return MixedTaskHistory(task_id, (root,), _TASK_COLUMNS,
        tuple(tuple(reader.native[key][column] for column in _TASK_COLUMNS) for key in sorted(reader.native)),
        tuple((key, *reader.bindings[key]) for key in sorted(reader.native)), (), ())


def select_cancel(conn: sqlite3.Connection, *, org_slug: str, task_id: str,
                  cascade: bool, budget: _ReadBudget) -> CancelSelection | None:
    """None selects compatibility positively, never as recovery from refusal.

    Lightweight descendant observations carry dependency/terminal predicates.
    Only selected tasks and necessary ancestors acquire full native rows. A
    shared source is an identity dependency, never an implicit downward seed.
    """
    layout = read_sequential_layout(conn, deadline=budget.deadline)
    if not (layout.sequential and layout.schema_version == 2 and layout.ownership == 2
            and layout.document in ('F', 'J') and layout.coding
            and (layout.document == 'J' or layout.owner_indexed)):
        return None

    reader = CancelRead(conn, org_slug, budget)
    nodes, bindings, runs = {}, reader.bindings, reader.runs
    owner, full, ancestry = reader.owner, reader.full, reader.ancestry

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
        if reader.compatible:
            return None
        for source in sources:
            expanded.add(source)
            if not layout.pending:
                # D42: old layouts retain the original all-source expansion and
                # its refusals; the unfinished index belongs to the suffix.
                for run in _engine_rows(conn, 'workflow_seq_runs', budget, 'source_task_id=?', (source,)):
                    members = _engine_rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run['id'],))
                    _check(len(members) == 1 and members[0]['wait_set_id'] == bindings[source][1]
                        and (members[0]['source_task_id'], members[0]['source_result_id'], members[0]['start_operation_key'])
                        == (source, run['source_result_id'], run['start_operation_key']))
                    discover(run['carrier_task_id'])
                continue
            # Native descendants already discover finished families. Keep the
            # unfinished check even for a carrier displaced outside this subtree.
            after = 0
            while True:
                keys, continuation = unfinished_keys(conn, source, budget, after=after)
                for run_id in keys:
                    found = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,))
                    _check(len(found) == 1)
                    run = found[0]
                    members = _engine_rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run['id'],))
                    _check(len(members) == 1 and members[0]['wait_set_id'] == bindings[source][1]
                        and (members[0]['source_task_id'], members[0]['source_result_id'], members[0]['start_operation_key'])
                        == (source, run['source_result_id'], run['start_operation_key']))
                    discover(run['carrier_task_id'])
                if continuation is None:
                    break
                after = continuation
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
    if reader.compatible:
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
    if reader.compatible:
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
    pins = CancelPins(conn, budget, conn.total_changes)
    for key in selected:
        callbacks = _rows(conn, 'task_results', ('id', 'decision_json'),
            (('integer',), ('text', 'null')), budget, where='task_id=?', args=(key,))
        for result_id, raw in callbacks:
            if not _coding_metadata_candidate(raw, location='task_results.decision_json'):
                continue
            source_runs = _engine_rows(conn, 'workflow_seq_runs', budget,
                'source_task_id=? AND source_result_id=?', (key, result_id))
            data = {'workflow_seq_runs': source_runs}
            data['workflow_seq_definitions'] = [row for identity in sorted({run['definition_id'] for run in source_runs})
                for row in pins.acquire(identity)]
            data['workflow_seq_settings'] = [row for identity in sorted({run['settings_id'] for run in source_runs})
                for row in _engine_rows(conn, 'workflow_seq_settings', budget, 'id=?', (identity,))]
            data['workflow_seq_source_memberships'] = [row for run in source_runs
                for row in _engine_rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run['id'],))]
            try:
                _refuse_coding_metadata(raw, location='task_results.decision_json', budget=budget,
                    result_id=result_id, sequential=data, compile_pin=pins.compile)
            except ValueError as exc:
                # The discriminator retains its original unsupported error when
                # recognition runs out of room. This cancel owner must expose
                # that original meter's typed refusal to the rollback adapter.
                if type(exc) is not ValueError:
                    raise
                cause, seen = exc.__cause__, set()
                while cause is not None and id(cause) not in seen:
                    seen.add(id(cause))
                    if (isinstance(cause, ReadExhaustion) and cause.allowance is budget
                            and cause.dimension in ('rows', 'bytes', 'work', 'sql', 'deadline')):
                        raise HistoryRefusal('read_' + cause.dimension + '_exhausted') from cause
                    cause = cause.__cause__
                raise
    history = MixedTaskHistory(task_id, tuple(sorted(set(selected_roots.values()))), _TASK_COLUMNS,
        tuple(tuple(selected[key][column] for column in _TASK_COLUMNS) for key in sorted(selected)),
        tuple((key, *bindings[key]) for key in sorted(selected)), (), ())
    return CancelSelection(selected, {key: runs[key] for key in selected_runs}, history, selected_roots, pins)
