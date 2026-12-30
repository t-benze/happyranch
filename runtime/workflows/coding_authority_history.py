"""Shared bounded storage and decoded-value accounting for current readers."""
from __future__ import annotations

import math
import re
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import ClassVar

from runtime.workflows._read_exhaustion import check as _budget_check, exhausted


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


def _token(value: object) -> None:
    _check(type(value) is str and re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', value) is not None)


@dataclass
class _Budget:
    consumed: int = 0
    accepted_rows: int = 0
    traversed: int = 0
    _byte_limit: ClassVar[int] = _BYTE_LIMIT
    _settle_records: ClassVar[bool] = False
    _record_opening: ClassVar[tuple[int, int, int] | None] = None
    _record_kept: ClassVar[int] = 0
    _record_kept_rows: ClassVar[int] = 0
    _record_exhaustion: ClassVar[BaseException | None] = None

    def _alive(self) -> None:
        if self._record_exhaustion is not None:
            raise self._record_exhaustion

    @contextmanager
    def startup_accounting(self, enabled: bool = True) -> Iterator[None]:
        """Complete observations opt into settling transient record work.

        Existing caller credit is never reset. Writer readers retain their
        cumulative admission/cancellation accounting, including nested calls.
        """
        self._alive()
        if not enabled or self._settle_records:
            yield
            return
        self._settle_records = True
        try:
            yield
        finally:
            del self._settle_records

    @contextmanager
    def record(self) -> Iterator[None]:
        """Release transient bytes/rows/work after one record or run check.

        Nested checks share the outer record's original hard allowance.
        Retained rows/copies, SQL and the absolute deadline never receive credit.
        An exhausted record is sticky, including a declined pre-reservation.
        """
        self._alive()
        if not self._settle_records or self._record_opening is not None:
            yield
            return
        self._record_opening = self.consumed, self.traversed, self.accepted_rows
        self._record_kept = 0
        self._record_kept_rows = 0
        try:
            yield
        except BaseException as exc:
            sql = getattr(self, '_sql_exhaustion', None)
            if sql is not None:
                exc.__cause__ = sql
            if self._record_exhaustion is None and exhausted(exc):
                self._record_exhaustion = exc
            raise
        finally:
            opening = self._record_opening
            if self._record_exhaustion is None:
                self.consumed = opening[0] + self._record_kept
                self.traversed = opening[1]
                self.accepted_rows = opening[2] + self._record_kept_rows
            del self._record_opening
            del self._record_kept
            del self._record_kept_rows
            if sys.exception() is None:
                self._alive()

    def keep(self, size: int, *, rows: int = 0) -> None:
        """Retain an already prepaid allocation; never manufacture credit."""
        self._alive()
        if self._record_opening is not None:
            _check(type(size) is int and 0 <= size <= self.consumed - self._record_opening[0] - self._record_kept)
            _check(type(rows) is int and 0 <= rows <= self.accepted_rows - self._record_opening[2] - self._record_kept_rows)
            self._record_kept += size
            self._record_kept_rows += rows

    @property
    def traversal_limit(self) -> int:
        return _TRAVERSAL_LIMIT

    def step(self) -> None:
        self._alive()
        self.traversed += 1
        limit = self.traversal_limit
        _budget_check(self.traversed <= limit, _check, self, 'work', 1, limit - self.traversed + 1)

    def candidate(self) -> None:
        self._alive()
        self.accepted_rows += 1
        _budget_check(self.accepted_rows <= _CALL_ROW_LIMIT, _check, self, 'rows', 1, _CALL_ROW_LIMIT - self.accepted_rows + 1)

    @property
    def remaining_bytes(self) -> int:
        self._alive()
        return self._byte_limit - self.consumed

    def _charge_reused(self, consumed: int, accepted_rows: int, traversed: int) -> None:
        """Import already-proved work once into an original default ledger.

        Only the unpublished load owner calls this after identity/snapshot proof.
        These are the same retained caps and exhaustion categories as fresh work;
        no allowance is created, replaced or widened, including on refusal.
        """
        self._alive()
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
                _budget_check(self.consumed <= self._byte_limit, _check, self, 'bytes',
                              len(value), self._byte_limit - self.consumed + len(value))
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
                    _budget_check(self.consumed <= self._byte_limit, _check, self, 'bytes',
                                  size, self._byte_limit - self.consumed + size)
        return values


def _bounded_rows(conn: sqlite3.Connection, table: str, columns: tuple[str, ...],
                  allowed: tuple[tuple[str, ...], ...], budget: _Budget, *,
                  where: str = '1', args: tuple = (), maximum: int = _CALL_ROW_LIMIT,
                  with_rowid: bool = False, value_limit: int = _VALUE_LIMIT,
                  pinned_rowid: bool = False,
                  selected_index: str | None = None,
                  startup_deadline: Callable[[BaseException], bool] | None = None,
                  repeat_probe: tuple[str, int, Callable[[int, int], bool]] | None = None) -> Iterator[tuple]:
    """Private trusted-schema composition; singleton keyset pages, no OFFSET.

    Every payload cell is withheld unless the WHOLE row fits its original
    storage classes, per-value byte caps and the current shared row/byte budget.
    Original typeof and a separate validity sentinel distinguish a refused
    projection from genuine nullable NULL. No raw oversize/invalid cell reaches
    Python. Singleton materialization evaluates whole-row shape/size once;
    all payload withholding and row/value guards remain. Complete observations
    settle per-row work while keeping acquired raw bytes charged. Rows yielded
    beyond the acquisition record stay charged; an enclosing validation record
    owns their lifetime and must keep any that survive it. SQL-engine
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
    select = 'SELECT rowid AS _scan_rowid,' + ','.join(names) + ' FROM ' + quote(table)
    if selected_index is not None:
        _check(not pinned_rowid and repeat_probe is None)
        select += ' INDEXED BY ' + quote(selected_index)
    ordered = select + ' WHERE (' + where + ') AND rowid>=? ORDER BY rowid LIMIT '
    projection = ('gated AS MATERIALIZED (SELECT *,(' + valid + ') AS _scan_valid FROM measured) '
             + 'SELECT _scan_rowid,_scan_valid,'
             + ','.join(f'CASE WHEN _scan_valid THEN {name} ELSE NULL END' for name in names)
             + ',' + ','.join(f'typeof({name})' for name in names)
             + ',CASE WHEN _scan_shape THEN _scan_size ELSE NULL END FROM gated')

    def measured(shape: str, size: str) -> str:
        return ('measured AS MATERIALIZED (SELECT *,(' + shape + ') AS _scan_shape,('
                + size + ') AS _scan_size FROM candidate), ')

    query = 'WITH candidate AS (' + ordered + '1), ' + measured(shape, size) + projection
    repeated = None
    if repeat_probe is not None:
        _check(not pinned_rowid)
    if pinned_rowid:
        # Only literal-schema rowid tables in an owned, unchanged snapshot.
        # Withhold the entire payload until the scalar gate passes, without
        # materializing two copies of every candidate in SQLite.
        scalars = ','.join(f'typeof({name}),length(CAST({name} AS BLOB))' for name in names)
        measure = (f'SELECT rowid,{scalars} FROM {quote(table)} WHERE ({where}) '
                   'AND rowid>=? ORDER BY rowid LIMIT 1')
        payload = f'SELECT {",".join(names)} FROM {quote(table)} WHERE rowid=?'
    after = -9223372036854775808
    count = 0
    cursor = conn.cursor()
    cursor.row_factory = None
    try:
        while True:
            enclosing_record = budget._record_opening is not None
            with budget.record():
                budget.step()  # includes terminal/overflow page traversal
                remaining = min(maximum - count, _CALL_ROW_LIMIT - budget.accepted_rows)
                if pinned_rowid:
                    _check(conn.in_transaction)
                    measured = cursor.execute(measure, args + (after,)).fetchone()
                    if measured is None:
                        return
                    identity, types, sizes = measured[0], measured[1::2], measured[2::2]
                    total = 0
                    for storage, length, choices in zip(types, sizes, allowed, strict=True):
                        if storage not in choices or (storage in ('text', 'blob') and length > value_limit):
                            total = None
                            break
                        if storage in ('text', 'blob'):
                            total += length
                    fits = total is not None and remaining > 0 and total <= budget.remaining_bytes
                    values = cursor.execute(payload, (identity,)).fetchone() if fits else (None,) * len(names)
                    _check(values is not None)
                    row = (identity, fits, *values, *types, total)
                else:
                    cursor.execute(repeated or query, args + (after, remaining, budget.remaining_bytes))
                    row = cursor.fetchone()
                if row is None:
                    return
                budget.candidate()  # charge rejected/overflow candidates too
                if not enclosing_record:
                    budget.keep(0, rows=1)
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
                        budget.keep(len(raw))
                        _check(len(raw) <= value_limit)
                        _budget_check(budget.remaining_bytes >= 0, _check, budget, 'bytes', len(raw), budget.remaining_bytes + len(raw))
                    elif storage == 'real':
                        _check(math.isfinite(value))
            yield (identity, *values, *types) if with_rowid else (*values, *types)
            if identity == _INTEGER_MAX:
                return
            after = identity + 1
            if repeat_probe is not None:
                first_column, width, eligible = repeat_probe
                repeat_probe = None
                if eligible(len(names), value_limit):
                    if all(choices[0] in ('text', 'blob', 'integer')
                           and choices in ((choices[0],), (choices[0], 'null')) for choices in allowed):
                        typed_gates = []
                        sizes = []
                        for name, choices in zip(names, allowed, strict=True):
                            kind = choices[0]
                            length = f'length(CAST({name} AS BLOB))'
                            test = '1' if kind == 'integer' else f'{length}<={value_limit}'
                            absent = f'{name} IS NULL' if 'null' in choices else '0'
                            typed_gates.append(f"(CASE typeof({name}) WHEN '{kind}' THEN {test} ELSE {absent} END)")
                            if kind != 'integer':
                                sizes.append(f'coalesce({length},0)')
                        shape, size = ' AND '.join(typed_gates), '+'.join(sizes) or '0'
                    hit = 'EXISTS(SELECT 1 FROM hit)'
                    # Declare the stock ordered query first to keep its binding
                    # positions. The point test reuses its direct arm and L.
                    lower = f'?{len(args) + 1}'
                    direct = quote(first_column) + ' IN (' + ','.join(f'?{i}' for i in range(1, width + 1)) + ')'
                    repeated = ('WITH ordered AS (' + ordered + '(NOT ' + hit + ')), '
                                + 'hit AS MATERIALIZED (SELECT 1 FROM ' + quote(table)
                                + ' WHERE rowid=' + lower + ' AND CASE WHEN ' + direct + ' THEN 1 ELSE 0 END), '
                                + 'candidate AS (' + select + ' WHERE rowid=' + lower + ' AND ' + hit
                                + ' UNION ALL SELECT * FROM ordered), '
                                + measured(shape, size) + projection)
    except (sqlite3.Error, UnicodeError, OverflowError) as exc:
        if startup_deadline is not None and startup_deadline(exc):
            raise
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


    # The shipped saved readers reconstruct the complete v1/v2 snapshot,
    # profiles and full mirror. Today's cache/roster/mirror are not witnesses.
