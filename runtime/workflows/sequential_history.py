"""Standalone U2a complete sequential-history and combined-structure reader.

Selected startup readers compose this complete reader. The result is storage
integrity, not current authorization, native settlement or engine availability.
Retained family data readers compose through an explicit scope; U2b installation
and U3 adapter authentication remain separate.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import cache
from typing import Annotated, ClassVar, Literal, TypeVar, TYPE_CHECKING

from pydantic import BeforeValidator, Field, WithJsonSchema, field_serializer, model_validator

from runtime.workflows._read_exhaustion import ReadExhaustion, check as _budget_check

from runtime.infrastructure.db._shared import _restore_progress_handler
from runtime.infrastructure.workflow_schema import (
    _candidate_reserve, _candidate_structure, _canonical_connection, _execute_ddl, _read_workflow_schema,
    _sequential_legacy_read,
    _schema_snapshot, _structure_cells,
)
from runtime.infrastructure.workflow_sequential_ownership import (
    SEQUENTIAL_V2_OWNERSHIP_DDL, sequential_ownership_ddl, sequential_binding_view_ddl,
    validate_sequential_ownership, validate_sequential_ownership_guards,
)
from runtime.infrastructure.workflow_sequential_schema import (
    SEQUENTIAL_TABLES, sequential_ddl, sequential_tables,
    CANONICAL_WORKFLOW_SEQUENTIAL_PENDING_DDL, SEQUENTIAL_PENDING_OBJECTS, author_reference, AUTHOR_TABLES, author_variant,
)
from runtime.infrastructure.workflow_task_ownership import (
    OWNERSHIP_DDL, binding_view_ddl,
)
from runtime.workflows.coding_authority_history import _Budget, _CALL_ROW_LIMIT, _bounded_rows, _decoded
from runtime.workflows.sequential_contracts import (
    DEFINITION_LIMIT, RESULT_LIMIT, BindingClaim, Closed, Counters, DefinitionPin,
    Limits, NextEdge, OutputRef, ResultEnvelope, StartCommand, TerminalEdge, _array,
    GenericDefinitionPin, GenericLimits,
)
from runtime.workflows.sequential_definition import (
    CompiledDefinition, GenericCompiledDefinition, _json, _record as _closed_record, compile_definition, parse_result, parse_start,
    parse_transition, validate_start,
)
from runtime.workflows.sequential_reducer import (
    ActiveVisit, AuthenticatedResult, Decision, RunState, reduce_result,
)

if TYPE_CHECKING:
    from runtime.infrastructure.workflow_coding_schema import _CodingInventory


class StorageSettings(Closed):
    """Internal snapshot encoding, not the future public settings command."""

    format: Literal['workflow-sequential-settings-storage@1']
    definition: DefinitionPin
    bindings: Annotated[tuple[BindingClaim, ...], BeforeValidator(_array), Field(min_length=1, max_length=16)]
    limits: Limits
    admission: Literal['Disabled', 'Allowed']


_GENERIC_LIMITS_SCHEMA = GenericLimits.model_json_schema()
_GENERIC_LIMITS_SCHEMA['properties']['node_revisions'] = {
    'type': 'object', 'maxProperties': 32,
    'propertyNames': {'pattern': '^[a-z][a-z0-9_]{0,63}$'},
    'additionalProperties': {'type': 'integer', 'minimum': 0, 'maximum': 63},
}


def _generic_limits_value(value: GenericLimits) -> dict:
    # Named generic bounds are objects on the wire, never tuple-pair arrays.
    result = value.model_dump(mode='json', exclude={'node_revisions'})
    if 'node_revisions' in value.model_fields_set:
        result['node_revisions'] = dict(value.node_revisions)
    return result


class GenericStorageSettings(Closed):
    """Role-free @2 caps/admission projection; original bytes retain their digest."""

    format: Literal['workflow-sequential-settings-storage@2']
    definition: GenericDefinitionPin
    limits: Annotated[GenericLimits, WithJsonSchema(_GENERIC_LIMITS_SCHEMA)]
    admission: Literal['Disabled', 'Allowed']

    @model_validator(mode='before')
    @classmethod
    def current_projection(cls, value: object) -> object:
        # Discard only the obsolete key, without interpreting its contents.
        # History owners authenticate the original bytes, never this projection.
        return {key: item for key, item in value.items() if key != 'bindings'} if isinstance(value, dict) else value

    @field_serializer('limits')
    def limits_value(self, value: GenericLimits) -> dict:
        return _generic_limits_value(value)


def _storage_settings(raw: bytes, budget: _ReadBudget) -> StorageSettings | GenericStorageSettings:
    value = _decode(raw, budget)
    owner = GenericStorageSettings if value.get('format') == 'workflow-sequential-settings-storage@2' else StorageSettings
    return owner.model_validate(value)


def _settings_bindings(snapshot: StorageSettings | GenericStorageSettings, definition: object) -> None:
    if isinstance(snapshot, GenericStorageSettings):
        return
    bindings = {item.role: item.principal for item in snapshot.bindings}
    roles = dict(definition.definition.roles)
    _require(len(bindings) == len(snapshot.bindings) and bindings.keys() <= roles.keys(), 'settings_pin_conflict')
    if isinstance(snapshot, StorageSettings):
        _require(bindings.keys() == roles.keys(), 'settings_pin_conflict')
    for role, requirement in roles.items() if isinstance(snapshot, StorageSettings) else ():
        _require(all(role not in bindings or other not in bindings or bindings[role] != bindings[other]
                     for other in requirement.independent_of), 'settings_independence_conflict')


@dataclass(frozen=True)
class SequentialLayout:
    document: str | None
    coding: bool
    owner_indexed: bool
    ownership: int
    sequential: bool
    schema_version: int = 1
    pending: bool = False
    authoring: int = 0  # absent, predecessor (1), revisioned (2)


@dataclass(frozen=True)
class SequentialHistory:
    layout: SequentialLayout
    status: Literal['new-engine unavailable', 'storage readable']
    definition_ids: tuple[str, ...]
    run_ids: tuple[str, ...]
    retained: tuple[str, _CodingInventory | None] | None = None


def _require(condition: bool, code: str) -> None:
    if not condition:
        from runtime.workflows.sequential_refusals import HistoryRefusal
        raise HistoryRefusal(code)


def _bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf8')


def _hashed(raw: object, digest: object) -> bytes:
    _require(type(raw) is bytes and 0 < len(raw) <= 1048576, 'bytes_invalid')
    _require(type(digest) is str and hashlib.sha256(raw).hexdigest() == digest, 'digest_invalid')
    return raw


def _record(raw: object, digest: object, keys: set[str], budget: _ReadBudget) -> dict:
    value = _decode(_hashed(raw, digest), budget)
    _require(value.keys() == keys, 'record_fields_invalid')
    return value


@dataclass
class _ReadBudget(_Budget):
    """Extend the finite retained ledger; complete reads settle transient work.

    Copy reservations cover decoded/model containers before parsing. Deadline
    and SQLite progress are cooperative, not hard RSS/OS-I/O guarantees. The
    caller must own the connection and its progress hook throughout this call.
    """

    deadline: float = field(default_factory=lambda: time.monotonic() + 5.0)
    sql_steps: int = 0
    sql_limit: int = 2000000
    _sql_exhaustion: ClassVar[ReadExhaustion | None] = None
    # Ownership and proofs are checked at every reference. Writers retain
    # callback copies for the snapshot; complete observations only need them
    # during replay of their owning run.
    generic_callbacks: dict[int, tuple[bytes, str]] = field(default_factory=dict)
    _run_callbacks: dict[int, tuple[bytes, str]] | None = field(default=None, init=False, repr=False)
    _snapshot: tuple[sqlite3.Connection, dict[str, tuple[tuple, ...]]] | None = field(
        default=None, init=False, repr=False, compare=False)

    @property
    def callback_cache(self) -> dict[int, tuple[bytes, str]]:
        return self.generic_callbacks if self._run_callbacks is None else self._run_callbacks

    def reserve_callback(self, size: int) -> None:
        self.reserve(size)
        if self._run_callbacks is None:
            self.keep(size)

    @contextmanager
    def run_record(self) -> Iterator[None]:
        """Complete observations can discard callback copies after replaying one run."""
        with self.record():
            if not self._settle_records or self._run_callbacks is not None:
                yield
                return
            self._run_callbacks = {}
            try:
                yield
            finally:
                self._run_callbacks = None

    @contextmanager
    def full_snapshot(self, conn: sqlite3.Connection, native: dict[str, tuple[tuple, ...]]) -> Iterator[None]:
        # Supplied ledgers may outlive this call. Never retain metadata across
        # reads, even on refusal or when borrowing a writer's transaction.
        previous = self._snapshot
        self._snapshot = (conn, native)
        try:
            yield
        finally:
            self._snapshot = previous

    @property
    def traversal_limit(self) -> int:
        return 65536

    @property
    def remaining_bytes(self) -> int:
        # Complete candidate AND independent reference metadata/copy work share
        # this finite ceiling; retained row/value caps still apply.
        self._alive()
        return 64 * 1048576 - self.consumed

    def check(self) -> None:
        self._alive()
        now = time.monotonic()
        _budget_check(now < self.deadline, lambda ok: _require(ok, 'read_deadline_exhausted'),
                      self, 'deadline', 0, self.deadline - now)

    def step(self) -> None:
        self.check()
        self.traversed += 1
        limit = self.traversal_limit
        _budget_check(self.traversed <= limit, lambda ok: _require(ok, 'read_work_exhausted'),
                      self, 'work', 1, limit - self.traversed + 1)

    def candidate(self) -> None:
        self.check()
        super().candidate()

    def reserve(self, size: int) -> None:
        self.step()
        self.consumed += size
        _budget_check(self.remaining_bytes >= 0, lambda ok: _require(ok, 'read_bytes_exhausted'),
                      self, 'bytes', size, self.remaining_bytes + size)

    def work(self, count: int) -> None:
        for _ in range(count):
            self.step()

    def progress(self) -> int:
        self.sql_steps += 1000
        if self.sql_steps > self.sql_limit:
            self._sql_exhaustion = ReadExhaustion('interrupted', self, 'sql', 1000,
                                                self.sql_limit - self.sql_steps + 1000)
            if self._settle_records:
                from runtime.workflows.sequential_refusals import HistoryRefusal
                self._record_exhaustion = HistoryRefusal('read_sql_exhausted')
                self._record_exhaustion.__cause__ = self._sql_exhaustion
            return 1
        now = time.monotonic()
        if now >= self.deadline:
            self._sql_exhaustion = ReadExhaustion('interrupted', self, 'deadline', 0, self.deadline - now)
            if self._settle_records:
                from runtime.workflows.sequential_refusals import HistoryRefusal
                self._record_exhaustion = HistoryRefusal('read_deadline_exhausted')
                self._record_exhaustion.__cause__ = self._sql_exhaustion
            return 1
        return 0


_sql_budgets: ContextVar[tuple[tuple[sqlite3.Connection, _ReadBudget], ...]] = ContextVar(
    'workflow_sequential_sql_budgets', default=(),
)


@contextmanager
def _sql_budget(conn: sqlite3.Connection, budget: _ReadBudget) -> Iterator[None]:
    budget.check()
    enclosing = next((owner for connection, owner in reversed(_sql_budgets.get()) if connection is conn), None)
    if enclosing is not None:
        budget.deadline = min(budget.deadline, enclosing.deadline)
    token = _sql_budgets.set((*_sql_budgets.get(), (conn, budget)))
    try:
        conn.set_progress_handler(budget.progress, 1000)
        from runtime.infrastructure.task_pause_journal import journal_read_scope
        with journal_read_scope(conn, budget):
            yield
        budget.check()
    except (ValueError, sqlite3.Error) as exc:
        if budget._sql_exhaustion is not None:
            raise exc from budget._sql_exhaustion
        raise
    finally:
        try:
            _sql_budgets.reset(token)
        finally:
            # A nested layout selector must not clear the retained reader's L meter
            # or its original deadline on the no-sequential fallback.
            _restore_progress_handler(conn, enclosing.progress if enclosing is not None else None)


def _rows(conn: sqlite3.Connection, table: str, metadata: tuple[tuple, ...],
          budget: _ReadBudget) -> Iterator[dict]:
    # Complete schema was independently matched; names/types are trusted only
    # after that match. Reuse pre-fetch typeof/length gating, never SELECT *.
    # These exact columns were acquired and matched inside this snapshot by
    # _read_layout. Reacquisition would charge the same metadata rows twice.
    if table == 'workflow_seq_pending':
        yield from _pending_rows(conn, budget)
        return
    names = tuple(row[1] for row in metadata)
    kinds = {'TEXT': 'text', 'INTEGER': 'integer', 'BLOB': 'blob'}
    allowed = tuple((kinds[row[2]],) + (() if row[3] else ('null',)) for row in metadata)
    for row in _bounded_rows(conn, table, names, allowed, budget, pinned_rowid=True):
        values = row[:len(names)]
        budget.reserve(512 + 128 * len(names))
        yield dict(zip(names, values, strict=True))


def _pending_rows(conn: sqlite3.Connection, budget: _ReadBudget, *,
                  where: str = '1', args: tuple = ()) -> Iterator[dict]:
    """Keyset acquisition for the key-only WITHOUT ROWID work list.

    The exact layout is already authenticated. Withhold both keys until their
    complete storage shape and byte size fit, just as the rowid reader does.
    Neither SQLite temporary memory nor execution time is a hard RSS bound.
    """
    after: tuple[str, str] | None = None
    cursor = conn.cursor()
    cursor.row_factory = None
    try:
        while True:
            budget.step()
            keyset = '' if after is None else ' AND (initiator_task_id,notification_id)>(?,?)'
            query = ("WITH candidate AS MATERIALIZED (SELECT initiator_task_id,notification_id "
                "FROM workflow_seq_pending WHERE (" + where + ")" + keyset +
                " ORDER BY initiator_task_id,notification_id LIMIT 1), "
                "measured AS MATERIALIZED (SELECT *,typeof(initiator_task_id)='text' AND "
                "typeof(notification_id)='text' AND length(CAST(initiator_task_id AS BLOB))<=1048576 "
                "AND length(CAST(notification_id AS BLOB))<=1048576 AS shape,"
                "length(CAST(initiator_task_id AS BLOB))+length(CAST(notification_id AS BLOB)) AS size "
                "FROM candidate) SELECT shape,size,"
                "CASE WHEN shape AND size<=? THEN initiator_task_id END,"
                "CASE WHEN shape AND size<=? THEN notification_id END FROM measured")
            cursor.execute(query, args + (() if after is None else after) +
                           (budget.remaining_bytes, budget.remaining_bytes))
            row = cursor.fetchone()
            if row is None:
                return
            budget.candidate()
            _require(row[0] == 1, 'identity_invalid')
            budget.reserve(row[1])
            _require(type(row[2]) is str and type(row[3]) is str, 'identity_invalid')
            budget.reserve(768)
            after = (row[2], row[3])
            yield dict(zip(('initiator_task_id', 'notification_id'), after, strict=True))
    finally:
        cursor.close()


def _native_rows(conn: sqlite3.Connection, table: str, columns: tuple[str, ...],
                 allowed: tuple[tuple[str, ...], ...], identity: object,
                 budget: _ReadBudget) -> list[tuple]:
    result = []
    pinned = table == 'workflow_seq_evidence' and budget._snapshot is not None and budget._snapshot[0] is conn
    for row in _bounded_rows(conn, table, columns, allowed, budget,
                             where='id=?', args=(identity,), maximum=1, pinned_rowid=pinned):
        copies = 512 + 24 * sum(len(value.encode('utf8')) for value in row[:len(columns)] if type(value) is str)
        budget.reserve(copies)
        budget.keep(copies)
        result.append(row[:len(columns)])
    return result


_Parsed = TypeVar('_Parsed')


def _decode(raw: bytes, budget: _ReadBudget) -> dict:
    budget.reserve(24 * len(raw) + 512)
    value = _json(raw, 1048576)
    _decoded(value, budget)
    return value


_OUTPUT_STRING_STRUCTURE = re.compile(rb'(?:[^"]++|"(?:[^"\\]++|\\[\s\S])*+")*+')
_OUTPUT_STRINGS = re.compile(rb'"(?:[^"\\]++|\\[\s\S])*+"')
_OUTPUT_LEAVES = re.compile(rb'\[[^][{}]*+\]|\{[^][{}]*+\}')
_OUTPUT_DELIMITERS = re.compile(rb'[][{}]')
_OUTPUT_LONG_INTEGER = re.compile(rb'[0-9]{20}')
_OUTPUT_FLOAT = re.compile(rb'[0-9][.eE]')


def _output_json(raw: bytes, budget: _ReadBudget) -> None:
    """Prove output integrity without a discarded Python node/byte walk.

    _outputs has already gated length/type/SHA. The original caller allowance
    (complete history or selected accept before COMMIT) covers native JSON
    decoding/canonical encoding plus all transient topology copies. Compiled
    scans mask strings and remove innermost containers in at most 24 rounds;
    Python work is bounded by depth, independently of scalar/member density.
    CPython's accelerated JSON path performs the actual parse/encode work.
    Suspect input uses the strict old decoder on this SAME budget, preserving
    refusal categories without making a digest an attestation of valid JSON.
    """
    budget.reserve(24 * len(raw) + 512)
    budget.reserve(4 * len(raw) + 512)
    budget.step()
    # Anchored, disjoint, possessive branches visit each byte at most once.
    # Only proven strings reach sub: every candidate then consumes a complete
    # string, so it cannot restart at escaped quotes in an unterminated suffix.
    if _OUTPUT_STRING_STRUCTURE.fullmatch(raw) is None:
        _decode(raw, budget)
        return
    budget.step()
    tokens = _OUTPUT_STRINGS.sub(b'""', raw)
    budget.step()
    if _OUTPUT_LONG_INTEGER.search(tokens):
        _decode(raw, budget)
        return
    topology = tokens
    # Each leaf candidate stops at the next delimiter: candidates cannot scan
    # overlapping interiors, even on malformed brackets. Each round is O(n),
    # at most 24 rounds. Integer/float/delimiter searches have fixed width.
    for _ in range(24):
        budget.step()
        reduced = _OUTPUT_LEAVES.sub(b'', topology)
        if reduced == topology:
            break
        topology = reduced
    budget.step()
    if _OUTPUT_DELIMITERS.search(topology):
        _decode(raw, budget)
        return
    budget.step()
    try:
        value = json.loads(raw.decode('utf8'))
    except (ValueError, TypeError, UnicodeError, RecursionError):
        _decode(raw, budget)
        return
    budget.step()
    try:
        canonical = _bytes(value)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        _decode(raw, budget)
        return
    budget.step()
    if type(value) is not dict or raw != canonical or _OUTPUT_FLOAT.search(tokens):
        _decode(raw, budget)
    budget.check()


def _parse(raw: bytes, parser: Callable[..., _Parsed], budget: _ReadBudget,
           **kwargs: object) -> _Parsed:
    # Reserve repeated JSON/model/copy work on every parse, including replay;
    # a retained row does not buy an unlimited number of decoded copies.
    budget.reserve(48 * len(raw) + 512)
    value = parser(raw, **kwargs)
    model = value.definition if isinstance(value, (CompiledDefinition, GenericCompiledDefinition)) else value
    _decoded(model.model_dump(mode='json'), budget)
    return value


def read_sequential_layout(conn: sqlite3.Connection, *, deadline: float | None = None) -> SequentialLayout:
    """Read complete dimensions with separate finite allowances in one snapshot."""
    observed = _ReadBudget()
    if deadline is not None:
        observed.deadline = min(observed.deadline, deadline)
    enclosing = next((owner for connection, owner in reversed(_sql_budgets.get()) if connection is conn), None)
    if enclosing is not None:
        observed.deadline = min(observed.deadline, enclosing.deadline)
    reference = _ReadBudget(deadline=observed.deadline)
    data = _ReadBudget(deadline=observed.deadline)
    with _schema_snapshot(conn):
        layout, _ = _read_layout(conn, observed, reference, data)
        data.check()
        return layout


@dataclass(frozen=True)
class _LiteralReference:
    structure: tuple
    work: int
    rows: int
    size: int
    sql_steps: int

    def charge(self, budget: _ReadBudget) -> None:
        # Preserve the complete B debit even though no reference SQL runs.
        # _candidate_reserve itself consumes one work step.
        _candidate_reserve(budget, self.size)
        budget.work(self.work - 1)
        for _ in range(self.rows):
            budget.candidate()
            # _structure_cells also requires room for the next fetch (even EOF).
            if budget.accepted_rows >= _CALL_ROW_LIMIT:
                from runtime.workflows._read_exhaustion import refuse
                refuse(ValueError('workflow_owner_budget_exhausted'), budget, 'rows', 1, 0)
        for _ in range(0, self.sql_steps, 1000):
            if budget.progress():
                raise sqlite3.OperationalError('interrupted') from budget._sql_exhaustion
        budget.check()


@cache
def _literal_row(row: tuple) -> tuple:
    """Share identical immutable metadata rows across the finite DDL variants."""
    return row


@cache
def _literal_reference(layout: SequentialLayout) -> _LiteralReference:
    """Only literal DDL and scalar tuples survive. Never accept an org connection."""
    document = layout.document
    assert document is not None
    meter = _ReadBudget()
    with _canonical_connection(document, coding_extension=layout.coding,
                               owner_indexed=layout.owner_indexed) as expected:
        with _sql_budget(expected, meter):
            if layout.sequential:
                _execute_ddl(expected, sequential_ddl(layout.schema_version))
            if layout.ownership == 2:
                expected.execute(sequential_ownership_ddl(layout.schema_version))
                expected.execute(sequential_binding_view_ddl(document, coding_extension=layout.coding,
                                                             schema_version=layout.schema_version))
            elif layout.ownership:
                expected.execute(OWNERSHIP_DDL)
                expected.execute(binding_view_ddl(document, coding_extension=layout.coding))
            if layout.pending:
                expected.execute('CREATE TABLE tasks(id TEXT PRIMARY KEY,parent_task_id TEXT,created_at TEXT,status TEXT)')
                expected.execute('CREATE TABLE task_results(id INTEGER PRIMARY KEY,task_id TEXT,agent TEXT,session_id TEXT)')
                _execute_ddl(expected, CANONICAL_WORKFLOW_SEQUENTIAL_PENDING_DDL)
            if layout.authoring:
                _execute_ddl(expected, author_reference(layout.authoring))
            structure = _candidate_structure(expected, meter)[0]
    structure = tuple(tuple(_literal_row(row) for row in part) for part in structure)
    return _LiteralReference(structure, meter.traversed, meter.accepted_rows, meter.consumed, meter.sql_steps)


def prepare_layout_references() -> None:
    """Warm every dimension selected by _read_layout before daemon org loading."""
    for document in 'FEGHIJ':
        for coding in (False, True):
            if document in 'IJ' and coding != (document == 'J'):
                continue
            for indexed in (False, True):
                for sequential, ownership, pending in (
                    (False, 0, False), (False, 1, False), (True, 0, False),
                    (True, 1, False), (True, 2, False), (True, 2, True),
                ):
                    supports_authoring = ownership == 2 and (pending or coding)
                    for authoring in ((0, 1, 2) if supports_authoring else (0,)):
                        _literal_reference(SequentialLayout(document, coding, indexed, ownership,
                            sequential, 2 if sequential else 1, pending, authoring))


def _read_layout(conn: sqlite3.Connection, observed: _ReadBudget,
                 reference: _ReadBudget, data: _ReadBudget) -> tuple[SequentialLayout, dict[str, tuple[tuple, ...]]]:
    """Compare the ENTIRE owned schema against independently built references.

    Observation selects only finite dimensions. No candidate DDL, object filter,
    baseline derivation, table stripping or database mutation is used. Existing
    literal reference construction retains its complete F/E/G/H/I/J semantics.
    """
    with _sql_budget(conn, observed):
        _require(not any(str(value).casefold().startswith('workflow_')
                         or str(value).casefold() in ('tasks', 'task_results')
                         for row in _structure_cells(conn, 'SELECT rowid,name,tbl_name FROM sqlite_temp_schema',
                             ('name', 'tbl_name'), ('rowid',), observed) for value in row), 'temporary_shadow_refused')
        actual = _candidate_structure(conn, observed)[0]
    names = {row[1] for row in actual[0]}
    sequential = any(str(name).casefold().startswith('workflow_seq_')
                     for row in actual[0] for name in row[1:3])
    if not names:
        return SequentialLayout(None, False, False, 0, False), {}
    coding = any(str(name).casefold().startswith('workflow_coding_')
                 for row in actual[0] for name in row[1:3])
    document = ('I' if 'workflow_document_revision_operations' in names else
                'H' if 'workflow_author_handoffs' in names else
                'G' if 'workflow_submission_schema_versions' in names else
                'E' if 'workflow_draft_adapter_versions' in names else 'F')
    if document == 'I' and coding:
        document = 'J'
    indexed = any(str(name).casefold().startswith('workflow_owner_') for name in names)
    marked = bool(names & {'workflow_task_ownership', 'workflow_task_owner_bindings'})
    # Select a finite literal dimension, then compare the entire independent
    # reference. Candidate SQL never becomes reference DDL. This also avoids
    # rebuilding both ownership references for an empty companion.
    companion2 = ' '.join(SEQUENTIAL_V2_OWNERSHIP_DDL.strip().removesuffix(';').split())
    schema_version = 2 if sequential else 1
    version2 = any(row[1] == 'workflow_task_ownership' and row[3] == companion2 for row in actual[0])
    versions = ((2,) if version2 and sequential else (1,)) if marked else (0,)
    pending = bool(names & SEQUENTIAL_PENDING_OBJECTS)
    for ownership in versions:
        if pending and ownership != 2:
            continue
        reference.step()
        layout = SequentialLayout(document, coding, indexed, ownership, sequential, schema_version, pending,
                                  author_variant(names, actual[1]) if ownership == 2 and (pending or coding) else 0)
        expected = _literal_reference(layout)
        expected.charge(reference)
        reference.work(sum(len(part) for part in actual) + sum(len(part) for part in expected.structure))
        if actual == expected.structure:
            # Use only the matching candidate's columns in this snapshot.
            data.reserve(128 * len(actual[1]))
            metadata = {table: columns for table, columns, _ in actual[1]}
            return layout, metadata
    raise ValueError('workflow_seq_complete_layout_mismatch')


def _native_contract(conn: sqlite3.Connection, budget: _ReadBudget, *,
                     observe_tasks_ddl: Callable[[str], None] | None = None) -> dict[str, tuple[tuple, ...]]:
    native = {}
    for table, key_type, columns in (
        ('tasks', 'TEXT', {'id', 'parent_task_id', 'assigned_agent', 'current_session_id'}),
        ('task_results', 'INTEGER', {'id', 'task_id', 'agent', 'session_id'}),
    ):
        found = list(_bounded_rows(conn, 'sqlite_schema', ('type', 'sql'), (('text',), ('text',)),
                                   budget, where='name=?', args=(table,), maximum=1))
        found = found[0] if found else None
        native[table] = tuple(_structure_cells(conn, 'SELECT * FROM pragma_table_xinfo(?)',
            ('cid', 'name', 'type', 'notnull', 'dflt_value', 'pk', 'hidden'), ('cid',), budget, (table,)))
        metadata = {row[1]: row for row in native[table]}
        _require(found is not None and found[0] == 'table' and columns <= metadata.keys(), 'native_schema_invalid')
        _require(metadata['id'][2].upper() == key_type and metadata['id'][5] == 1
                 and sum(bool(row[5]) for row in metadata.values()) == 1, 'native_key_invalid')
        if table == 'task_results':
            _require('AUTOINCREMENT' in found[1].upper(), 'native_integer_identity_required')
        elif observe_tasks_ddl is not None:
            observe_tasks_ddl(found[1])
    return native


def _result(conn: sqlite3.Connection, result_id: object, task: str, principal: str, session: str,
            budget: _ReadBudget) -> None:
    _require(type(result_id) is int and result_id > 0, 'result_identity_invalid')
    rows = _native_rows(conn, 'task_results', ('id', 'task_id', 'agent', 'session_id'),
                        (('integer',), ('text',), ('text',), ('text',)), result_id, budget)
    _require(rows == [(result_id, task, principal, session)], 'native_result_conflict')


def _definitions(conn: sqlite3.Connection, data: dict[str, list[dict]], budget: _ReadBudget,
                 org_slug: str, *, publications=None) -> dict[str, CompiledDefinition | GenericCompiledDefinition]:
    result = {}
    for row in data['workflow_seq_definitions']:
        budget.step()
        from runtime.workflows.sequential_definition import compile_generic_definition
        compiler = compile_generic_definition if row['compiler_pin'] == 'workflow-sequential-compiler@2' else compile_definition
        compiled = _parse(_hashed(row['definition_bytes'], row['definition_digest']),
                          compiler, budget, source_digest=row['source_digest'])
        pin = compiled.pin
        _require((row['identity'], row['version'], row['compiler_pin'], row['validator_pin'],
                  row['interpreter_pin'], row['capability_pin']) ==
                 (pin.identity, pin.version, pin.compiler, pin.validator, pin.interpreter, pin.capabilities),
                 'definition_pin_conflict')
        from runtime.workflows.sequential_release import check_release_links, reserved_pin
        canonical = reserved_pin(row['id'], compiled)
        if canonical:
            check_release_links(conn, row['id'], canonical)
        elif pin.identity.startswith('org/'):
            from runtime.workflows.sequential_authoring import check_version
            with budget.record():
                check_version(conn, org_slug, row['id'], compiled, budget, publications)
        result[row['id']] = compiled
    return result


def _complete_definitions(conn: sqlite3.Connection, data: dict[str, list[dict]], budget: _ReadBudget,
                          org_slug: str):
    # Complete observations need every authenticated pin for settings, but
    # only runs can use an authored graph afterwards. Never refund a live
    # model. Writers retain cumulative accounting. Selected reads never
    # construct publication indexes or borrow a complete snapshot.
    if not any(data.get(table) for table in AUTHOR_TABLES):
        return _definitions(conn, data, budget, org_slug), {}
    from runtime.workflows.sequential_authoring import PublicationIndex
    publications = PublicationIndex(org_slug, data, budget)
    budget.reserve(512 + 128 * len(data['workflow_seq_runs']))
    used = {run['definition_id'] for run in data['workflow_seq_runs']}
    definitions, pins = {}, {}
    for row in data['workflow_seq_definitions']:
        key = row['id']
        single = {'workflow_seq_definitions': [row]}
        if not budget._settle_records or key in used or not row['identity'].startswith('org/'):
            definitions.update(_definitions(conn, single, budget, org_slug, publications=publications))
            continue
        with budget.record():
            pin = _definitions(conn, single, budget, org_slug, publications=publications)[key].pin
            _require(isinstance(pin, GenericDefinitionPin), 'definition_pin_conflict')
            # Keep the pin's share of the prepaid _parse model allowance.
            # The original raw row and its containers were charged by _rows.
            budget.keep(48 * len(_bytes(pin.model_dump(mode='json'))) + 512)
            pins[key] = pin
    publications.finish(org_slug, data, definitions, pins, budget)
    return definitions, pins


def _settings_actor(conn: sqlite3.Connection, target: dict, operation: dict,
                    snapshot: StorageSettings | GenericStorageSettings, budget: _ReadBudget) -> None:
    # Legacy venue settings use free operator labels. Authored workflows
    # have only Founder Setup or an exact paired publication. The owning
    # definition was already authenticated by _definitions in this snapshot.
    if operation['principal'] == 'founder' or not isinstance(snapshot, GenericStorageSettings):
        return
    if not target['definition_identity'].startswith('org/'):
        _require(not operation['principal'].startswith('agent:'), 'author_settings_conflict')
        return
    budget.step()
    _require(conn.execute('SELECT 1 FROM workflow_seq_author_versions WHERE settings_id=? '
                          'AND definition_id=? AND org_slug=? AND principal=?',
                          (target['id'], target['definition_id'], target['org_slug'],
                           operation['principal'])).fetchone() is not None, 'author_settings_conflict')


def _settings(conn: sqlite3.Connection, data: dict[str, list[dict]], definitions: dict[str, CompiledDefinition],
              org_slug: str, budget: _ReadBudget, *,
              pins: dict[str, GenericDefinitionPin] | None = None) -> tuple[dict[str, dict], dict[str, StorageSettings]]:
    rows = {row['id']: row for row in data['workflow_seq_settings']}
    snapshots = {}
    generations: dict[str, list[int]] = {}
    for key, row in rows.items():
        budget.step()
        definition = definitions.get(row['definition_id'])
        pin = definition.pin if definition is not None else (pins or {}).get(row['definition_id'])
        _require(row['org_slug'] == org_slug and pin is not None, 'settings_owner_invalid')
        snapshot = _storage_settings(_hashed(row['snapshot_bytes'], row['snapshot_digest']), budget)
        _require(snapshot.definition == pin and row['definition_identity'] == pin.identity, 'settings_pin_conflict')
        if definition is not None:
            _settings_bindings(snapshot, definition)
        else:
            _require(isinstance(snapshot, GenericStorageSettings), 'settings_pin_conflict')
        generations.setdefault(row['definition_identity'], []).append(row['generation'])
        snapshots[key] = snapshot
    for values in generations.values():
        _require(sorted(values) == list(range(1, len(values) + 1)), 'settings_generation_gap')
    seen = set()
    for row in data['workflow_seq_settings_operations']:
        budget.step()
        target = rows.get(row['settings_id'])
        _require(target is not None and target['id'] not in seen and row['org_slug'] == org_slug,
                 'settings_operation_conflict')
        _settings_actor(conn, target, row, snapshots[target['id']], budget)
        request = _record(row['request_bytes'], row['request_digest'], {
            'format', 'operation_key', 'principal', 'settings_id', 'expected_generation', 'snapshot_digest'}, budget)
        receipt = _record(row['receipt_bytes'], row['receipt_digest'], {
            'format', 'operation_id', 'settings_id', 'generation', 'snapshot_digest'}, budget)
        _require(request['format'] in ('workflow-sequential-settings-operation-storage@1',
                 'workflow-sequential-admission-operation-storage@1')
                 and (request['format'] != 'workflow-sequential-admission-operation-storage@1'
                      or row['principal'] == 'founder'), 'settings_request_conflict')
        _require(_bytes(request) == _bytes(dict(format=request['format'],
                 operation_key=row['operation_key'], principal=row['principal'], settings_id=target['id'],
                 expected_generation=target['generation'] - 1, snapshot_digest=target['snapshot_digest'])),
                 'settings_request_conflict')
        _require(_bytes(receipt) == _bytes(dict(format='workflow-sequential-settings-receipt-storage@1',
                 operation_id=row['id'], settings_id=target['id'], generation=target['generation'],
                 snapshot_digest=target['snapshot_digest'])), 'settings_receipt_conflict')
        seen.add(target['id'])
    _require(seen == rows.keys(), 'settings_operation_missing')
    return rows, snapshots


def _outputs(data: dict[str, list[dict]], visits: dict[str, dict], runs: dict[str, dict],
             definitions: dict[str, CompiledDefinition], budget: _ReadBudget) -> dict[str, list[dict]]:
    selected: dict[str, list[dict]] = {}
    for row in data['workflow_seq_outputs']:
        with budget.record():
            budget.step()
            if budget._settle_records:
                budget.reserve(512)
                budget.keep(512)
            visit = visits.get(row['visit_id'])
            _require(visit is not None and visit['run_id'] == row['run_id'] and row['run_id'] in runs,
                     'output_owner_conflict')
            run = runs[row['run_id']]
            definition = definitions[run['definition_id']].definition
            recipients = _decode(row['recipients_bytes'], budget)
            _require(set(recipients) == {'roles'} and type(recipients['roles']) is list
                     and bool(recipients['roles']) and all(type(role) is str for role in recipients['roles'])
                     and len(set(recipients['roles'])) == len(recipients['roles'])
                     and set(recipients['roles']) <= dict(definition.roles).keys(), 'output_recipients_invalid')
            _hashed(row['content_bytes'], row['content_digest'])
            _require((row['task_id'], row['session_id'], row['result_id'], row['epoch']) ==
                     (visit['task_id'], visit['session_id'], visit['result_id'], visit['epoch']),
                     'output_result_conflict')
            if run.get('engine_version', 1) == 2:
                from runtime.workflows.sequential_definition import validate_generic_content
                _require(row['engine_version'] == 2 and row['epoch'] is None, 'output_result_conflict')
                budget.reserve(8 * len(row['content_bytes']) + 512)
                validate_generic_content(row['contract'], row['content_bytes'])
                selected.setdefault(visit['id'], []).append(dict(slot=row['slot'], contract=row['contract'],
                    version=visit['ordinal'], producer_visit=visit['id'], task_id=row['task_id'], session_id=row['session_id'],
                    result_id=row['result_id'], digest=row['content_digest']))
                continue
            if row['contract'] == 'immutable-document@1':
                row['content_bytes'].decode('utf8')
            else:
                # Domain content integrity only; capability and repository semantics
                # are checked by the future trusted U5 adapter, not unsigned bytes.
                _output_json(row['content_bytes'], budget)
            selected.setdefault(visit['id'], []).append(dict(slot=row['slot'], contract=row['contract'],
                epoch=row['epoch'], producer_visit=visit['id'], task_id=row['task_id'], session_id=row['session_id'],
                result_id=row['result_id'], digest=row['content_digest']))
    return selected


def _event_payload(row: dict, budget: _ReadBudget) -> None:
    payload = _record(row['event_bytes'], row['event_digest'], {
        'format', 'kind', 'run_id', 'sequence', 'operation_key', 'prior_digest'}, budget)
    _require(_bytes(payload) == _bytes(dict(format='workflow-sequential-storage-event@1', kind=row['kind'],
             run_id=row['run_id'], sequence=row['sequence'], operation_key=row['operation_key'],
             prior_digest=row['prior_digest'])), 'event_payload_conflict')


def _selection(visit: dict, budget: _ReadBudget) -> tuple[OutputRef, ...]:
    value = _record(visit['input_selection_bytes'], visit['input_selection_digest'], {'outputs'}, budget)
    _require(type(value['outputs']) is list and len(value['outputs']) <= 32, 'input_selection_invalid')
    result = tuple(OutputRef.model_validate(item) for item in value['outputs'])
    _require(len({item.slot for item in result}) == len(result), 'input_selection_duplicate')
    return result


_WIRE_TOKENS = re.compile(rb'"(?:[^"\\]++|\\[\s\S])*+"|[][{},:]')


_WireRecord = TypeVar('_WireRecord', StartCommand, ResultEnvelope)


def _wire_record(raw: bytes, parser: Callable[[bytes], _WireRecord],
                 model: type[_WireRecord], maximum: int, budget: _ReadBudget) -> _WireRecord:
    # No speculative scan on a nearly spent original allowance. 1024 bounds
    # the decoded walk of either VALID closed model; <=2048 tokens follow.
    # Malformed inputs may have any density, so the planner itself stops at
    # 2048 tokens and invokes the original strict parser on this SAME budget.
    original = 48 * len(raw) + 512
    buffers = 20 * len(raw) + 512
    planning = 256 * 2049
    if (65536 - budget.traversed < 4096
            or budget.remaining_bytes < original + buffers + planning):
        return _parse(raw, parser, budget)
    # Charge buffers/matcher before the first native scan, and every token
    # before creating its match. Nothing is reset, refunded or scanned free.
    budget.reserve(buffers)
    if _OUTPUT_STRING_STRUCTURE.fullmatch(raw) is None:
        return _parse(raw, parser, budget)
    depth = tokens = containers = 0
    matches = _WIRE_TOKENS.finditer(raw)
    while True:
        budget.reserve(256)
        match = next(matches, None)
        if match is None:
            break
        tokens += 1
        char = raw[match.start()]
        if char in (91, 123):
            depth += 1
            containers += 1
        elif char in (93, 125):
            depth -= 1
        if (depth < 0 or depth > 24 or tokens >= 2048
                or 20 * len(raw) + 4096 * containers + 256 * tokens > 48 * len(raw)):
            return _parse(raw, parser, budget)
    budget.reserve(4096 * containers + 512)
    value = _json(raw, maximum)
    result = _closed_record(model, value)
    _decoded(value, budget)
    return result


def _run_history(conn: sqlite3.Connection, run: dict, compiled: CompiledDefinition,
                 settings: dict, snapshot: StorageSettings, visits: list[dict],
                 events: list[dict], outputs: dict[str, list[dict]], budget: _ReadBudget,
                 observations: list[dict]) -> None:
    from runtime.workflows.sequential_business_hold import validate_business_holds
    budget.reserve(512 + 128 * len(visits))
    hold = validate_business_holds(conn, rows=observations, run=run,
        visits={visit['id']: visit for visit in visits}, events=events, compiled=compiled, budget=budget)
    start = _wire_record(_hashed(run['start_bytes'], run['start_digest']),
                         parse_start, StartCommand, DEFINITION_LIMIT, budget)
    original = Limits.model_validate(_decode(run['original_limits_bytes'], budget))
    limits = validate_start(start, compiled, original_limits=original)
    _require(start.operation_key == run['start_operation_key']
             and start.settings.generation == settings['generation']
             and start.settings.snapshot_digest == settings['snapshot_digest']
             and start.bindings == snapshot.bindings and snapshot.admission == 'Allowed'
             and all(getattr(start.lower_limits, key) <= getattr(snapshot.limits, key)
                     for key in Limits.model_fields), 'admission_pin_conflict')
    _result(conn, run['source_result_id'], run['source_task_id'], run['source_principal'], run['source_session_id'], budget)
    source = _native_rows(conn, 'tasks', ('assigned_agent',), (('text',),), run['source_task_id'], budget)
    carrier = _native_rows(conn, 'tasks', ('parent_task_id', 'current_session_id'),
        (('text', 'null'), ('text', 'null')), run['carrier_task_id'], budget)
    _require(source == [(run['source_principal'],)] and carrier == [(run['source_task_id'], None)],
             'source_carrier_conflict')
    _require([row['ordinal'] for row in visits] == list(range(1, len(visits) + 1))
             and 0 < len(visits) <= limits.max_visits, 'visit_order_invalid')
    _require([row['sequence'] for row in events] == list(range(1, len(events) + 1))
             and 0 < len(events) <= limits.max_events and events[0]['kind'] == 'admitted', 'event_order_invalid')
    nodes = {node.id: node for node in compiled.definition.nodes}
    bindings = {binding.role: binding.principal for binding in start.bindings}
    by_id = {visit['id']: visit for visit in visits}
    authenticated: dict[str, AuthenticatedResult] = {}
    budget.reserve(512 + 128 * len(visits))
    for visit in visits:
        budget.step()
        node = nodes.get(visit['node_id'])
        _require(node is not None and visit['principal'] == bindings[node.role], 'visit_binding_conflict')
        task = _native_rows(conn, 'tasks', ('parent_task_id', 'assigned_agent'),
            (('text', 'null'), ('text',)), visit['task_id'], budget)
        _require(task == [(run['carrier_task_id'], visit['principal'])], 'visit_task_conflict')
        _selection(visit, budget)
        if visit['result_id'] is not None:
            _result(conn, visit['result_id'], visit['task_id'], visit['principal'], visit['session_id'], budget)
            envelope = _wire_record(_hashed(visit['result_bytes'], visit['result_digest']),
                                    parse_result, ResultEnvelope, RESULT_LIMIT, budget)
            checks = _decode(visit['verified_checks_bytes'], budget)
            _require(set(checks) == {'checks'}, 'verified_checks_invalid')
            authenticated[visit['id']] = AuthenticatedResult(task_id=visit['task_id'], session_id=visit['session_id'],
                result_id=visit['result_id'], envelope=envelope, verified_checks=checks['checks'])
            actual_outputs = sorted(outputs.get(visit['id'], []), key=lambda item: item['slot'])
            _require(actual_outputs == sorted((item.model_dump() for item in envelope.outputs),
                                              key=lambda item: item['slot']), 'output_envelope_conflict')
            _require(envelope.run_id == run['id'] and envelope.visit_id == visit['id']
                     and envelope.definition_digest == compiled.pin.definition_digest
                     and envelope.input_selection_digest == visit['input_selection_digest'], 'result_envelope_conflict')
            if node.output_contract.type == 'guarded-repository-merge@1' and envelope.outputs:
                from runtime.workflows.sequential_coding_final_history import validate_final_output
                validate_final_output(conn, run=run, visit=visit, compiled=compiled, start=start,
                    visits=visits, events=events, outputs=outputs, original=original,
                    envelope=envelope, verified_checks=checks['checks'], budget=budget)
        else:
            _require(not outputs.get(visit['id']) and visit['state'] not in ('completed', 'failed'), 'visit_result_missing')
    first = visits[0]
    _require(first['node_id'] == compiled.definition.entry_node and first['epoch'] == 1 and not _selection(first, budget)
             and first['predecessor_event_id'] is None, 'entry_visit_invalid')
    counters = Counters(epoch=1, content_returns=0, visits=1, events=0)
    selections, findings, receipts = (), (), ()
    active, state, prior = first, 'active', '0' * 64
    allocated = {first['id']}
    for event in events:
        budget.step()
        _require(event['prior_digest'] == prior, 'event_chain_invalid')
        _hashed(event['event_bytes'], event['event_digest'])
        if event['kind'] == 'transition':
            _require(state == 'active' and active is not None and active['result_id'] is not None
                     and event['source_visit_id'] == active['id']
                     and event['source_result_id'] == active['result_id'], 'transition_source_invalid')
            transition = _parse(event['event_bytes'], parse_transition, budget)
            result = authenticated[active['id']]
            envelope = result.envelope
            current = ActiveVisit(node=active['node_id'], visit_id=active['id'], task_id=active['task_id'],
                session_id=active['session_id'], epoch=active['epoch'], input_selection_digest=active['input_selection_digest'])
            budget.work(len(receipts) + len(selections) + len(findings))
            budget.reserve(256 * (len(receipts) + len(selections) + len(findings)))
            decision: Decision = reduce_result(compiled, RunState(run_id=run['id'],
                definition_digest=compiled.pin.definition_digest, original_limits=original,
                lower_limits=start.lower_limits, counters=counters, active_visit=current,
                selections=selections, findings=findings, receipts=receipts), result)
            _require((transition.run_id, transition.definition_digest, transition.source_visit,
                      transition.source_result, transition.result_digest, transition.node, transition.outcome,
                      transition.prior_cas, transition.prior_event_digest, transition.before, transition.after,
                      transition.invalidated, transition.edge) ==
                     (run['id'], compiled.pin.definition_digest, active['id'], active['result_id'],
                      decision.result_digest, active['node_id'], decision.outcome, event['sequence'] - 2,
                      prior, decision.before, decision.after, decision.invalidated, decision.edge),
                     'transition_reducer_conflict')
            digest = envelope.outputs[0].digest if envelope.outputs else None
            _require(transition.output_digest == digest, 'transition_output_conflict')
            counters, selections, findings = decision.after, decision.selections, decision.findings
            receipts += (decision,)
            if isinstance(decision.edge, NextEdge):
                successor = transition.successor
                next_visit = None if successor is None else by_id.get(successor.visit_id)
                _require(next_visit is not None and next_visit['id'] not in allocated
                         and (next_visit['node_id'], next_visit['task_id'], next_visit['epoch'], next_visit['ordinal'],
                              next_visit['predecessor_event_id']) ==
                         (successor.node, successor.task_id, counters.epoch, counters.visits, event['id']),
                         'successor_conflict')
                _require(decision.activation is not None
                         and _selection(next_visit, budget) == decision.activation.inputs, 'successor_input_conflict')
                _require(active['state'] == 'completed' and active['selected'] == 0, 'retired_visit_invalid')
                allocated.add(next_visit['id'])
                active = next_visit
            elif isinstance(decision.edge, TerminalEdge):
                _require(active['state'] == 'completed' and active['selected'] == 0, 'terminal_visit_invalid')
                active, state = None, 'completed'
            elif decision.edge.action == 'fail':
                _require(active['state'] == 'failed' and active['selected'] == 0, 'failed_visit_invalid')
                active, state = None, 'failed'
            else:
                state = 'held'
        else:
            _event_payload(event, budget)
            if event['kind'] == 'admitted':
                _require(event['sequence'] == 1, 'duplicate_admission')
            elif event['kind'] == 'cancelled':
                _require(state in ('active', 'held') and active is not None
                         and active['state'] == 'cancelled' and active['selected'] == 0, 'cancellation_conflict')
                active, state = None, 'cancelled'
            else:
                _require(event['kind'] == 'returned' and state == 'completed'
                         and event is events[-1], 'return_conflict')
        prior = event['event_digest']
        if hold is not None and event['id'] == hold['last_event_id']:
            _require(state == 'active' and active is not None and active['id'] == hold['visit_id']
                     and active['result_id'] is None, 'business_hold_prefix_conflict')
            state = 'held'
    _require(allocated == by_id.keys() and run['state'] == state and run['cas'] == len(events) - 1
             and run['event_count'] == len(events) and run['last_event_id'] == events[-1]['id']
             and (run['epoch'], run['content_returns'], run['visit_count']) ==
             (counters.epoch, counters.content_returns, counters.visits), 'run_history_conflict')
    selected = [visit['id'] for visit in visits if visit['selected']]
    _require(run['active_visit_id'] == (None if active is None else active['id'])
             and selected == ([] if active is None else [active['id']]), 'active_pointer_conflict')
    if state == 'held':
        _require(active is not None and active['state'] == 'held', 'held_visit_invalid')
    elif state == 'active':
        _require(active is not None and active['state'] in ('queued', 'running', 'waiting')
                 and (active['state'] != 'queued' or (active['session_id'] is None and active['result_id'] is None)),
                 'active_visit_invalid')


def _auxiliary(conn: sqlite3.Connection, data: dict[str, list[dict]], runs: dict[str, dict], visits: dict[str, dict],
               events: dict[str, dict], budget: _ReadBudget,
               definitions: dict[str, CompiledDefinition]) -> None:
    from runtime.workflows.sequential_repository_subject import validate_subject
    subjects: dict[str, list[dict]] = {}
    for row in data['workflow_seq_evidence']:
        with budget.record():
            budget.step()
            _require(row['kind'] in ('preflight', 'review', 'qa', 'intent', 'action', 'observation', 'terminal', 'outer'),
                     'evidence_kind_invalid')
            _require(row['run_id'] in runs and (row['visit_id'] is None or
                     (row['visit_id'] in visits and visits[row['visit_id']]['run_id'] == row['run_id'])),
                     'evidence_owner_conflict')
            if runs[row['run_id']].get('engine_version', 1) == 2:
                # The generic native reconstruction has already authenticated all
                # terminal/outer bindings, bytes, digests and payloads in this same
                # snapshot. Avoid decoding those same proofs in each auxiliary pass.
                _require(row['kind'] in ('terminal', 'outer'), 'generic_evidence_unavailable')
                continue
            if row['kind'] == 'preflight':
                _require(type(row['evidence_bytes']) is bytes and 0 < len(row['evidence_bytes']) <= 16384,
                         'subject_bytes_invalid')
                subjects.setdefault(row['run_id'], []).append(row)
            _decode(_hashed(row['evidence_bytes'], row['evidence_digest']), budget)
            if row['result_id'] is not None:
                _result(conn, row['result_id'], row['task_id'], row['principal'], row['session_id'], budget)
                run = runs[row['run_id']]
                visit = visits.get(row['visit_id'])
                _require((visit is not None and row['task_id'] == visit['task_id']) or
                         (row['visit_id'] is None and row['task_id'] == run['source_task_id']), 'evidence_task_conflict')
    for run_id, rows in subjects.items():
        run = runs[run_id]
        budget.work(len(visits))
        validate_subject(conn, rows=rows, run=run,
            visits={key: value for key, value in visits.items() if value['run_id'] == run_id},
            compiled=definitions[run['definition_id']], budget=budget)
    notifications: dict[str, dict] = {}
    for row in data['workflow_seq_outbox']:
        with budget.record():
            budget.step()
            event = events.get(row['event_id'])
            run = runs.get(row['run_id'])
            _require(event is not None and run is not None and event['run_id'] == run['id'], 'outbox_event_conflict')
            payload = _record(row['notification_bytes'], row['notification_digest'], {
                'format', 'notification_id', 'event_id', 'run_id', 'visit_id', 'task_id', 'kind'}, budget)
            _require(_bytes(payload) == _bytes(dict(format='workflow-sequential-notification-storage@1', notification_id=row['id'],
                     event_id=event['id'], run_id=run['id'], visit_id=row['visit_id'], task_id=row['task_id'], kind=row['kind'])),
                     'outbox_payload_conflict')
            if row['kind'] == 'visit_queued':
                visit = visits.get(row['visit_id'])
                _require(visit is not None and visit['run_id'] == run['id'] and row['task_id'] == visit['task_id']
                         and ((visit['ordinal'] == 1 and event['kind'] == 'admitted')
                              or visit['predecessor_event_id'] == event['id'])
                         and visit['id'] not in notifications, 'outbox_visit_conflict')
                notifications[visit['id']] = row
            else:
                _require(row['kind'] == 'run_return' and event['kind'] == 'returned'
                         and row['visit_id'] is None and row['task_id'] == run['source_task_id'], 'outbox_return_conflict')
    _require(notifications.keys() == visits.keys(), 'outbox_visit_missing')
    returned = {row['id'] for row in events.values() if row['kind'] == 'returned'}
    actual_returns = {row['event_id'] for row in data['workflow_seq_outbox'] if row['kind'] == 'run_return'}
    _require(returned == actual_returns, 'outbox_return_missing')


def _legacy_history(conn: sqlite3.Connection, org_slug: str, budget: _ReadBudget,
                    sequential_rows: dict[str, list[dict]] | None = None, *,
                    retained_budget: _Budget | None = None,
                    ) -> tuple[str, _CodingInventory | None]:
    # Exact retained budget/native connection and original per-call caps. The
    # new reader's schema/copy work has wider limits, so it cannot be seeded
    # into the retained narrower counters. Keep the outer totals intact and
    # charge this phase's consumption on both success and refusal below.
    legacy_budget = _Budget() if retained_budget is None else retained_budget
    opening = legacy_budget.consumed, legacy_budget.accepted_rows, legacy_budget.traversed
    try:
        with legacy_budget.startup_accounting(budget._settle_records):
            if sequential_rows is None:
                retained = _read_workflow_schema(conn, expected_org_slug=org_slug, budget=legacy_budget)
            else:
                # Same one-read context as workflow_schema:863-878, with the actual
                # caller budget preserved.
                if not conn.in_transaction or _sequential_legacy_read.get() is not None:
                    raise ValueError('workflow_seq_legacy_reader_requires_snapshot')
                token = _sequential_legacy_read.set((conn, sequential_rows))
                try:
                    retained = _read_workflow_schema(conn, expected_org_slug=org_slug, budget=legacy_budget)
                finally:
                    _sequential_legacy_read.reset(token)
    finally:
        # Charge only this call's deltas, even on refusal. Source and changed
        # target keep the SAME original retained ledger, without double charge.
        budget.consumed += legacy_budget.consumed - opening[0]
        budget.accepted_rows += legacy_budget.accepted_rows - opening[1]
        budget.traversed += legacy_budget.traversed - opening[2]
    _budget_check(budget.accepted_rows <= _CALL_ROW_LIMIT, lambda ok: _require(ok, 'read_rows_exhausted'),
                  budget, 'rows', budget.accepted_rows, _CALL_ROW_LIMIT)
    budget.reserve(0)
    return retained


def _cancellation_identities(data: dict[str, list[dict]], budget: _ReadBudget) -> Iterator[int]:
    visits = {row['id']: row for row in data['workflow_seq_visits']}
    for run in data['workflow_seq_runs']:
        budget.check()
        if run['engine_version'] != 2 or run['state'] not in ('running', 'held'):
            continue
        identity = sum(len(run[key].encode('utf8')) for key in (
            'id', 'source_task_id', 'source_principal', 'source_session_id', 'carrier_task_id'))
        visit = visits.get(run['active_visit_id'])
        if visit is not None:
            identity += sum(len(visit[key].encode('utf8')) for key in (
                'id', 'task_id', 'principal', 'session_id') if visit[key] is not None)
        yield identity


def _reserve_generic_cancellation(data: dict[str, list[dict]], budget: _ReadBudget, *,
                                  layout: SequentialLayout | None = None) -> None:
    """Non-cancel commit headroom, charged AFTER the authenticated read.

    Per unfinished @2 run, 16 MiB covers the max 1414488-byte native carrier
    (5*n+512 digest charge), two 16 KiB original proofs including their two
    auxiliary decodes, two 48 KiB events and a 48 KiB control/receipt, raw rows,
    native lookups and projection/container overhead. 128 copies of the known
    source/visit identity bytes additionally cover repeated native ownership
    checks, without assuming small externally assigned task/principal/SIDs.
    History payloads have already been charged in full: their sizes/counts do
    not enter this future delta. Eligible callers pass one addressed run on its
    fresh OWN meter. Classic writes authenticate the whole source and
    scan all unfinished identities. Each cancellation must fit independently
    after that work. Only identity bytes vary, so the largest delta checks every
    run on every axis without resetting the meter or adding future operations.
    Pending-layout fallback and unscoped primitive callers keep the sum.
    """
    identities = _cancellation_identities(data, budget)
    if layout is not None and not layout.pending:
        largest = max(identities, default=None)
        if largest is None:
            return
        identities = iter((largest,))
    for identity in identities:
        budget.reserve(16 * 1048576 + 128 * identity)
        # The finite row/traversal ledgers also retain room for the two events,
        # one control, original proofs and their fixed-shape reconstruction.
        budget.work(4096)
        for _ in range(32):
            budget.candidate()
        budget.sql_steps += 65536
        _budget_check(budget.sql_steps <= budget.sql_limit,
                      lambda ok: _require(ok, 'read_sql_exhausted'), budget,
                      'sql', 65536, budget.sql_limit - budget.sql_steps + 65536)


def read_sequential_history(conn: sqlite3.Connection, *, expected_org_slug: str,
                            retained_budget: _Budget | None = None,
                            deadline: float | None = None,
                            ownership_sql_limit: int = 32000000,
                            task_id: str | None = None,
                            reserve_cancellation: bool = False,
                            startup: bool = False,
                            settle_records: bool = True,
                            _budgets: tuple[_ReadBudget, _ReadBudget, _ReadBudget, _ReadBudget] | None = None,
                            _recognized_layout: tuple[SequentialLayout, dict[str, tuple[tuple, ...]]] | None = None,
                            ) -> SequentialHistory:
    """Validate all sequential rows and complete combined schema in one snapshot.

    Absent storage, missing definitions or ownership != 2 is unavailable.
    Valid installed storage needs no settings or runs to be readable.
    A readable inventory is not an installed engine, admission, authorization
    or safe-to-launch disposition.
    Original complete document/Coding readers validate retained data on both
    legacy-only and combined layouts. Their recursive structure checks select
    complete combined references only inside the explicit new-reader scope.
    An explicit task_id adds the inert U6a native/ownership closure after that
    oracle, under the same snapshot, original data allowance and deadline.
    Default callers retain the original result type and validation path.
    Complete observations settle transient bytes/rows/work after each record/run.
    Writer callers explicitly keep cumulative accounting; cancellation reserves
    always keep it. Supplied ledgers retain all credit spent before this call.
    Complete reads retain full FKs and parts 2–7. Physical integrity checking
    belongs to explicit installation and the independent daily advisory monitor.
    The explicit offline Coding and installer operators may size SQL-only ordinary-history
    guards up to 640M steps. Every predicate and acquired workflow-data allowance
    remains unchanged; default/runtime/venue callers retain the original 32M limit.
    """
    _require(type(expected_org_slug) is str and bool(expected_org_slug), 'org_required')
    _require(type(ownership_sql_limit) is int and 32000000 <= ownership_sql_limit <= 640000000,
             'ownership_sql_limit_invalid')
    _require(task_id is None or (type(task_id) is str and bool(task_id) and '\x00' not in task_id),
             'mixed_task_identity_invalid')
    if _budgets is None:
        observed = _ReadBudget() if deadline is None else _ReadBudget(deadline=deadline)
        reference = _ReadBudget(deadline=observed.deadline)
        budget = _ReadBudget(deadline=observed.deadline)
        legacy = _ReadBudget(deadline=observed.deadline, sql_limit=ownership_sql_limit)
    else:
        # Mixed-write absence probes and complete fallback are ONE read. Keep
        # every preceding charge, including SQL and the original deadline.
        observed, reference, budget, legacy = _budgets
        _require(all(type(item) is _ReadBudget and item.deadline == deadline
                     for item in _budgets) and len({id(item) for item in _budgets}) == 4
                 and all(item.sql_limit == 2000000 for item in _budgets[:3])
                 and legacy.sql_limit == ownership_sql_limit, 'read_budget_invalid')
        for item in _budgets:
            item.check()
    _require(type(startup) is bool and not (startup and reserve_cancellation), 'read_budget_invalid')
    _require(type(settle_records) is bool, 'read_budget_invalid')
    with budget.startup_accounting(startup or (settle_records and not reserve_cancellation)), _schema_snapshot(conn):
        if _recognized_layout is None:
            layout, metadata = _read_layout(conn, observed, reference, budget)
        else:
            # The mixed composition just ran this exact comparator, on these
            # original ledgers in the SAME unchanged snapshot. Reacquiring it
            # would spend A/B twice before the complete fallback even starts.
            _require(_budgets is not None and conn.in_transaction, 'read_budget_invalid')
            layout, metadata = _recognized_layout
        if not layout.sequential:
            _require(task_id is None, 'mixed_history_unavailable')
            retained = None
            if layout.document is not None:
                with _sql_budget(conn, legacy):
                    retained = _legacy_history(conn, expected_org_slug, budget, retained_budget=retained_budget)
            budget.check()
            return SequentialHistory(layout, 'new-engine unavailable', (), (), retained)
        with _sql_budget(conn, observed):
            native = _native_contract(conn, observed)
        with _sql_budget(conn, budget), budget.full_snapshot(conn, native):
            tables = sequential_tables(layout.schema_version, pending=layout.pending)
            if layout.authoring:
                tables += AUTHOR_TABLES
            data = {table: list(_rows(conn, table, metadata[table], budget)) for table in tables}
            _require([tuple(row.values()) for row in data['workflow_seq_schema_versions']] == [(layout.schema_version,)],
                     'schema_marker_invalid')
            for table in tables:
                _require(conn.execute('PRAGMA foreign_key_check(' + table + ')').fetchone() is None, 'foreign_key_invalid')
            if layout.schema_version == 2 and not any(row['engine_version'] == 2 for row in data['workflow_seq_outputs']):
                _require(all(row['engine_version'] == 1 for row in data['workflow_seq_outputs']),
                         'schema2_runtime_history_unavailable')
            for table in tables:
                for row in data[table]:
                    with budget.record():
                        budget.step()
                        for name, value in row.items():
                            if name in ('version', 'generation', 'epoch', 'content_returns', 'visit_count',
                                        'event_count', 'cas', 'ordinal', 'sequence', 'selected'):
                                _require(type(value) is int or (row.get('engine_version') == 2
                                         and name in ('epoch', 'content_returns') and value is None),
                                         'integer_storage_required')
                            elif name.endswith('result_id'):
                                _require(value is None or (type(value) is int and value > 0), 'result_identity_invalid')
                            elif name.endswith(('_id', '_principal')) or name in ('id', 'org_slug', 'principal', 'operation_key', 'start_operation_key'):
                                _require(value is None or (type(value) is str and bool(value) and '\x00' not in value), 'identity_invalid')
            definitions, pins = _complete_definitions(conn, data, budget, expected_org_slug)
            settings, snapshots = _settings(conn, data, definitions, expected_org_slug, budget, pins=pins)
            runs = {row['id']: row for row in data['workflow_seq_runs']}
            visits = {row['id']: row for row in data['workflow_seq_visits']}
            events = {row['id']: row for row in data['workflow_seq_events']}
            outputs = _outputs(data, visits, runs, definitions, budget)
            _require(not runs or layout.ownership == 2, 'companion_ownership_required')
            by_run_visits: dict[str, list[dict]] = {}
            by_run_events: dict[str, list[dict]] = {}
            observations: dict[str, list[dict]] = {}
            for row in data['workflow_seq_evidence']:
                budget.step()
                if row['kind'] == 'observation':
                    _require(row['run_id'] in runs, 'evidence_owner_conflict')
                    observations.setdefault(row['run_id'], []).append(row)
            for rows, grouped in ((visits.values(), by_run_visits), (events.values(), by_run_events)):
                for row in rows:
                    budget.step()
                    _require(row['run_id'] in runs, 'orphan_history')
                    grouped.setdefault(row['run_id'], []).append(row)
            start_keys = set()
            for run in runs.values():
                with budget.run_record():
                    budget.step()
                    key = ((run['org_slug'], run['source_principal'], run['source_task_id'], run['start_operation_key'])
                        if run.get('engine_version', 1) == 2 else
                        (run['org_slug'], run['source_principal'], run['start_operation_key']))
                    _require(key not in start_keys, 'start_operation_conflict')
                    start_keys.add(key)
                    setting = settings.get(run['settings_id'])
                    _require(run['org_slug'] == expected_org_slug and run['definition_id'] in definitions
                             and setting is not None and setting['definition_id'] == run['definition_id'], 'run_pin_invalid')
                    run_visits, run_events = by_run_visits.get(run['id'], []), by_run_events.get(run['id'], [])
                    for rows in (run_visits, run_events):
                        budget.work(len(rows) * max(1, len(rows).bit_length()))
                    if run.get('engine_version', 1) == 2:
                        from runtime.workflows.sequential_run_validation import _generic_admission_history
                        _generic_admission_history(conn, org_slug=expected_org_slug, run=run,
                            compiled=definitions[run['definition_id']], settings=setting, snapshot=snapshots[setting['id']],
                            data=data, budget=budget)
                    else:
                        _run_history(conn, run, definitions[run['definition_id']], setting, snapshots[setting['id']],
                            sorted(run_visits, key=lambda row: row['ordinal']),
                            sorted(run_events, key=lambda row: row['sequence']), outputs, budget,
                            observations.get(run['id'], []))
            if layout.schema_version == 2:
                _require(all(row['run_id'] in runs and runs[row['run_id']]['engine_version'] == 2
                             for row in data['workflow_seq_assignments']), 'assignment_owner_conflict')
                _require(all(row['run_id'] in runs and runs[row['run_id']]['engine_version'] == 2
                             for table in ('workflow_seq_controls', 'workflow_seq_node_counters')
                             for row in data[table]), 'control_owner_conflict')
            if layout.schema_version == 2:
                from runtime.workflows.sequential_initiator import validate_initiator_history
                validate_initiator_history(conn, data, runs, visits, events, definitions, budget, expected_org_slug)
            _auxiliary(conn, data, runs, visits, events, budget, definitions)
            if layout.ownership:
                validate_sequential_ownership(conn, org_slug=expected_org_slug, budget=budget,
                    runs={key: row for key, row in runs.items() if row.get('engine_version', 1) == 1},
                    visits={key: row for key, row in visits.items() if row.get('engine_version', 1) == 1})
        # Enroll only fully authenticated new rows; recursive old readers still
        # compare complete combined references and every retained data family.
        with _sql_budget(conn, legacy):
            if layout.ownership:
                # The guard charges data to C, but only L owns these SQL ticks.
                # Preserve the native exception until _sql_budget attaches L's cause.
                def startup_deadline(error: BaseException) -> bool:
                    active = _sql_budgets.get()
                    cause = legacy._sql_exhaustion
                    return (isinstance(error, sqlite3.OperationalError)
                            and getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_INTERRUPT
                            and bool(active) and active[-1][0] is conn and active[-1][1] is legacy
                            and isinstance(cause, ReadExhaustion) and cause.allowance is legacy
                            and cause.code == 'interrupted' and cause.dimension == 'deadline')

                validate_sequential_ownership_guards(
                    conn, budget=budget, startup_deadline=startup_deadline if startup else None)
            retained = _legacy_history(conn, expected_org_slug, budget, data,
                                       retained_budget=retained_budget)
        if reserve_cancellation:
            _reserve_generic_cancellation(data, budget, layout=layout)
        budget.check()
        ready = bool((definitions or pins) and layout.ownership == 2)
        result = SequentialHistory(layout, 'storage readable' if ready else 'new-engine unavailable',
                                   tuple(sorted((*definitions, *pins))), tuple(sorted(runs)), retained)
        if task_id is not None:
            from runtime.workflows.sequential_mixed_history import (
                MixedSequentialHistory, close_mixed_history_uncommitted,
            )
            _require(layout.ownership == 2, 'companion_ownership_required')
            with _sql_budget(conn, budget):
                closure = close_mixed_history_uncommitted(conn, org_slug=expected_org_slug,
                                                          task_id=task_id, budget=budget)
            result = MixedSequentialHistory(result.layout, result.status, result.definition_ids,
                                            result.run_ids, result.retained, closure)
    budget.check()
    return result
