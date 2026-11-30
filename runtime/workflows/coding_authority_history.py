"""SELECT-only native setup issuance history and K2b complete cold closure.

Caller must first admit the complete native schema and own a coherent SQLite
read transaction, connection and lock for the whole call (raw native values,
no custom converters). This reader neither begins nor ends that transaction.
It establishes retained row/command/admission/publication and setup containment
facts only. It never authenticates a live human, grants current access, proves
task/session/result ancestry. The historical public reader selects no current
pointer. K2b's complete storage composition additionally validates the latest
pointer without treating it as current authority. No cache, roster, file,
object or network is read. Each producer supplies its own complete current-use
consumers; future-stage readers do not precede human setup production.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime

from runtime.workflows._read_exhaustion import check as _budget_check


_VALUE_LIMIT = 1048576
_BYTE_LIMIT = 16 * _VALUE_LIMIT
_CALL_ROW_LIMIT = 8192
# Includes retained schema and closed multi-template Start@2 recognition.
# A two-template Start@2 batch exceeds the former 16384-step allowance.
_TRAVERSAL_LIMIT = 32768
_INTEGER_MAX = 9223372036854775807
_REFUSAL = 'coding_authority_history_invalid'


class CodingAuthorityHistoryError(ValueError):
    """Category-only refusal; no native row, bytes or SQL diagnostics."""


def _check(condition: bool) -> None:
    if not condition:
        raise CodingAuthorityHistoryError(_REFUSAL)


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _text(value: object) -> None:
    _check(type(value) is str and bool(value) and '\x00' not in value
           and len(value.encode('utf8')) <= _VALUE_LIMIT)


def _token(value: object) -> None:
    _check(type(value) is str and re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', value) is not None)


def _integer(value: object, minimum: int = 0) -> None:
    _check(type(value) is int and minimum <= value <= _INTEGER_MAX)


@dataclass
class _Budget:
    consumed: int = 0
    accepted_rows: int = 0
    traversed: int = 0

    @property
    def traversal_limit(self) -> int:
        return _TRAVERSAL_LIMIT

    def step(self) -> None:
        self.traversed += 1
        _budget_check(self.traversed <= _TRAVERSAL_LIMIT, _check, self, 'work', 1, _TRAVERSAL_LIMIT - self.traversed + 1)

    def candidate(self) -> None:
        self.accepted_rows += 1
        _budget_check(self.accepted_rows <= _CALL_ROW_LIMIT, _check, self, 'rows', 1, _CALL_ROW_LIMIT - self.accepted_rows + 1)

    @property
    def remaining_bytes(self) -> int:
        return _BYTE_LIMIT - self.consumed

    def _charge_reused(self, consumed: int, accepted_rows: int, traversed: int) -> None:
        """Import already-proved work once into an original default ledger.

        Only the unpublished load owner calls this after identity/snapshot proof.
        These are the same retained caps and exhaustion categories as fresh work;
        no allowance is created, replaced or widened, including on refusal.
        """
        self.traversed += traversed
        _budget_check(self.traversed <= _TRAVERSAL_LIMIT, _check, self, 'work', traversed,
                      _TRAVERSAL_LIMIT - self.traversed + traversed)
        self.accepted_rows += accepted_rows
        _budget_check(self.accepted_rows <= _CALL_ROW_LIMIT, _check, self, 'rows', accepted_rows,
                      _CALL_ROW_LIMIT - self.accepted_rows + accepted_rows)
        self.consumed += consumed
        _budget_check(self.consumed <= _BYTE_LIMIT, _check, self, 'bytes', consumed,
                      _BYTE_LIMIT - self.consumed + consumed)

    def native_row(self, row: tuple, allowed: tuple[tuple[str, ...], ...]) -> tuple:
        """Already charged candidate; native TEXT is projected as raw BLOB.

        Nullable/empty free text and finite REAL are native-record facts only.
        The existing mandatory setup/admission row path below stays strict.
        """
        count = len(allowed)
        _check(len(row) == 2 * count)
        values, types = row[:count], row[count:]
        native = {'text': bytes, 'integer': int, 'real': float, 'null': type(None)}
        for value, storage, choices in zip(values, types, allowed):
            _check(storage in choices and type(value) is native[storage])
            if storage == 'text':
                _check(len(value) <= _VALUE_LIMIT)
                _check(value.decode('utf8').encode('utf8') == value)
                self.consumed += len(value)
                _budget_check(self.consumed <= _BYTE_LIMIT, _check, self, 'bytes', len(value), _BYTE_LIMIT - self.consumed + len(value))
            elif storage == 'real':
                _check(math.isfinite(value))
        return values

    def row(self, row: tuple, types: tuple[str, ...], *, counted: bool = False,
            charged: bool = False) -> tuple:
        if not counted:
            self.candidate()
        count = len(types)
        _check(len(row) == 2 * count and row[count:] == types)
        values = row[:count]
        native = {'text': str, 'integer': int, 'blob': bytes, 'null': type(None)}
        for value, storage in zip(values, types):
            _check(type(value) is native[storage])
            if storage in ('text', 'blob'):
                size = len(value.encode('utf8')) if storage == 'text' else len(value)
                _check(0 < size <= _VALUE_LIMIT)
                if not charged:
                    self.consumed += size
                    _budget_check(self.consumed <= _BYTE_LIMIT, _check, self, 'bytes', size, _BYTE_LIMIT - self.consumed + size)
        return values


def _bounded_rows(conn: sqlite3.Connection, table: str, columns: tuple[str, ...],
                  allowed: tuple[tuple[str, ...], ...], budget: _Budget, *,
                  where: str = '1', args: tuple = (), maximum: int = _CALL_ROW_LIMIT,
                  with_rowid: bool = False, value_limit: int = _VALUE_LIMIT) -> Iterator[tuple]:
    """Private trusted-schema composition; singleton keyset pages, no OFFSET.

    Every payload cell is withheld unless the WHOLE row fits its original
    storage classes, per-value byte caps and the current shared row/byte budget.
    Original typeof and a separate validity sentinel distinguish a refused
    projection from genuine nullable NULL. No raw oversize/invalid cell reaches
    Python. Singleton materialization evaluates whole-row shape/size once;
    all payload withholding and logical charges remain unchanged. SQL-engine
    work/memory and decoded object memory are not bounded.
    """
    def quote(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'
    _check(type(value_limit) is int and 0 < value_limit <= 16777216)
    names = tuple(map(quote, columns))
    _check(len(names) == len(allowed) and bool(names))
    size = '+'.join(f"CASE WHEN typeof({name}) IN ('text','blob') "
                    f"THEN length(CAST({name} AS BLOB)) ELSE 0 END" for name in names)
    gates = []
    for name, choices in zip(names, allowed, strict=True):
        kinds = ','.join("'" + kind + "'" for kind in choices)
        gates.append(f"(typeof({name}) IN ({kinds}) AND (typeof({name}) NOT IN ('text','blob') "
                     f"OR length(CAST({name} AS BLOB))<={value_limit}))")
    shape = ' AND '.join(gates)
    valid = '_scan_shape AND ? > 0 AND _scan_size<=?'
    query = ('WITH candidate AS (SELECT rowid AS _scan_rowid,' + ','.join(names)
             + ' FROM ' + quote(table) + ' WHERE (' + where
             + ') AND rowid>=? ORDER BY rowid LIMIT 1), '
             + 'measured AS MATERIALIZED (SELECT *,(' + shape + ') AS _scan_shape,('
             + size + ') AS _scan_size FROM candidate), '
             + 'gated AS MATERIALIZED (SELECT *,(' + valid + ') AS _scan_valid FROM measured) '
             + 'SELECT _scan_rowid,_scan_valid,'
             + ','.join(f'CASE WHEN _scan_valid THEN {name} ELSE NULL END' for name in names)
             + ',' + ','.join(f'typeof({name})' for name in names)
             + ',CASE WHEN _scan_shape THEN _scan_size ELSE NULL END FROM gated')
    after = -9223372036854775808
    count = 0
    cursor = conn.cursor()
    cursor.row_factory = None
    try:
        while True:
            budget.step()  # includes terminal/overflow page traversal
            cursor.execute(query, args + (after, min(maximum - count,
                _CALL_ROW_LIMIT - budget.accepted_rows), budget.remaining_bytes))
            row = cursor.fetchone()
            if row is None:
                return
            budget.candidate()  # charge rejected/overflow candidates too
            count += 1
            if count <= maximum and row[-1] is not None:
                _budget_check(row[-1] <= budget.remaining_bytes, _check, budget, 'bytes', row[-1], budget.remaining_bytes)
            _check(count <= maximum and row[1] == 1)
            identity, values, types = row[0], row[2:2 + len(names)], row[2 + len(names):-1]
            _check(type(identity) is int and identity >= after)
            native = {'text': str, 'blob': bytes, 'integer': int,
                      'real': float, 'null': type(None)}
            for value, storage, choices in zip(values, types, allowed, strict=True):
                budget.step()
                _check(storage in choices and type(value) is native[storage])
                if storage in ('text', 'blob'):
                    raw = value.encode('utf8') if storage == 'text' else value
                    budget.consumed += len(raw)
                    _check(len(raw) <= value_limit)
                    _budget_check(budget.remaining_bytes >= 0, _check, budget, 'bytes', len(raw), budget.remaining_bytes + len(raw))
                elif storage == 'real':
                    _check(math.isfinite(value))
            yield (identity, *values, *types) if with_rowid else (*values, *types)
            if identity == _INTEGER_MAX:
                return
            after = identity + 1
    except (sqlite3.Error, UnicodeError, OverflowError):
        raise CodingAuthorityHistoryError(_REFUSAL) from None
    finally:
        cursor.close()


def _decoded(value: object, budget: _Budget) -> object:
    """Account traversal of an already decoded bounded value, no new parser."""
    pending = [value]
    while pending:
        item = pending.pop()
        budget.step()
        if type(item) is dict:
            pending.extend(item.keys())
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
    return value


def _rows(conn: sqlite3.Connection, sql: str, args: tuple,
          maximum: int, budget: _Budget | None = None) -> Iterator[tuple]:
    # All SQL call sites below are fixed-table literal parameterized SELECTs.
    # Cursor-local factory preserves caller configuration, never normalizes
    # native NULL/BLOB/TEXT/INTEGER or materializes an unbounded result set.
    # Every projected value has an exact native storage-class gate. TEXT
    # uses BLOB length (including multibyte/NUL suffixes); BLOB uses byte
    # length; INTEGER returns only a native scalar. Invalid/oversize values
    # become NULL, retaining original typeof evidence for refusal. Genuine
    # nullable owner NULL stays NULL; no bytes are coerced or truncated.
    # These gates bound each value before fetch, not SQLite engine memory.
    # _Budget accounts aggregate accepted raw bytes after each bounded fetch;
    # a refused row and decoded/copied structures are not retained-byte totals.
    cursor = conn.cursor()
    cursor.row_factory = None
    try:
        cursor.execute(sql, args)
        count = 0
        while (row := cursor.fetchone()) is not None:
            if budget is not None:
                budget.candidate()
            count += 1
            _check(count <= maximum)
            yield row
    finally:
        cursor.close()


def _capture_admission(conn: sqlite3.Connection, expected: dict,
                       capture: dict, budget: _Budget) -> None:
    # Private composition only: callers first parse the complete saved owner
    # and derive all five expected columns from its original command/capture.
    rows = list(_bounded_rows(conn, 'workflow_admission_records',
        ('id', 'namespace', 'generation', 'request_digest', 'admitted_by'),
        (('text',), ('text',), ('integer',), ('text',), ('text',)), budget,
        where='id=?', args=(expected['id'],), maximum=1))
    _check(len(rows) == 1)
    actual = budget.row(rows[0], ('text', 'text', 'integer', 'text', 'text'), counted=True, charged=True)
    _check(actual == tuple(expected[key] for key in (
        'id', 'namespace', 'generation', 'request_digest', 'admitted_by')))
    evidence = capture['profile_evidence']
    pointer = evidence['pointer']
    ready = evidence['ready']
    journals = list(_bounded_rows(conn, 'workflow_publication_journals',
        ('id', 'namespace', 'generation', 'expected_generation', 'snapshot_bytes',
         'snapshot_digest', 'publisher', 'publisher_invocation', 'profile_fence',
         'state', 'recovery_owner', 'file_phase_owner'),
        (('text',), ('text',), ('integer',), ('integer',), ('blob',), ('text',),
         ('text',), ('text',), ('integer',), ('text',), ('text',), ('null', 'text')),
        budget, where='id=? OR (namespace=? AND generation=? AND snapshot_digest=?)',
        args=(pointer['journal_id'], ready['namespace'], ready['generation'],
              ready['snapshot_digest']), maximum=1))
    _check(len(journals) == 1)
    # All twelve native columns are retained and type-checked; the nullable
    # file-phase owner stays NULL or TEXT exactly as stored, never coerced.
    owner_type = journals[0][-1]
    _check(owner_type in ('null', 'text'))
    journal = budget.row(journals[0], (
        'text', 'text', 'integer', 'integer', 'blob', 'text', 'text', 'text',
        'integer', 'text', 'text', owner_type), counted=True, charged=True)
    (identity, namespace, generation, previous, raw, digest, publisher, invocation,
     fence, state, recovery, owner) = journal
    _token(identity)
    _integer(generation, 1)
    _integer(previous)
    _integer(fence)
    for value in (publisher, invocation, recovery):
        _text(value)
    if owner is not None:
        _text(owner)
    snapshot = base64.b64decode(capture['snapshot_bytes_base64'], validate=True)
    _check(identity == pointer['journal_id'] and namespace == expected['namespace'] == ready['namespace']
           and generation == expected['generation'] == ready['generation'] == pointer['current_generation']
           and generation == previous + 1 and raw == snapshot == bytes.fromhex(ready['snapshot_bytes_hex'])
           and digest == _digest(raw) == ready['snapshot_digest'] == pointer['snapshot_digest']
           and fence == pointer['profile_fence'] and state == 'cache_installed')
    # The shipped saved readers reconstruct the complete v1/v2 snapshot,
    # profiles and full mirror. Today's cache/roster/mirror are not witnesses.
