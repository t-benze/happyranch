"""Org-local conflict keys for ordinary v2 omissions.

Raw SQL can only dirty a proof. Only the projection checked against the current
audit cells can certify it. The installer, audit writer and snapshot reader
borrow their caller's locked transaction, never a second connection.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing
import sqlite3
from typing import Any

from runtime.models import AUTHORITY_POLICY_V2_RESULT_STAGE_ACTION as ACTION, decode_authority_policy_v2_json

_FIELDS = ('invalid', 'result_key', 'attempt_key', 'binding_key', 'sid',
           'task_cell', 'task_json', 'agent_cell', 'agent_json')
_COLUMNS = ','.join(_FIELDS)
_KEYS = ('result_key', 'attempt_key', 'binding_key')
_PAIRS = tuple((agent, task) for agent in ('agent_cell', 'agent_json')
               for task in ('task_cell', 'task_json'))
_STAGE = f"action='{ACTION}'"
# Select length before transporting a cell into Python, including in the
# promotion trigger. Keep BLOBs distinct from the database text encoding.
_CELLS = ','.join(f'typeof({name}), CASE WHEN length(CAST({name} AS BLOB))<=1048576 '
                  f'THEN CAST({name} AS BLOB) END' for name in ('task_id', 'agent', 'payload'))


def _trigger(name: str, event: str, body: str) -> str:
    return f'CREATE TRIGGER ordinary_stage_{name} {event} BEGIN\n{body}\nEND'


# INSERT OR REPLACE need not fire a DELETE trigger. Reconcile the destination
# even on non-stage arrivals, and retire the old ID on a rowid move.
_DESTINATION = f"""
    DELETE FROM ordinary_stage_proof WHERE id=NEW.id AND NOT (NEW.{_STAGE});
    UPDATE ordinary_stage_proof SET raw=1-certified WHERE id=NEW.id AND NEW.{_STAGE};
    INSERT INTO ordinary_stage_proof(id)
        SELECT NEW.id WHERE NEW.{_STAGE} AND NOT EXISTS
        (SELECT 1 FROM ordinary_stage_proof WHERE id=NEW.id);
    SELECT RAISE(ABORT,'stage invalidation failed')
        WHERE CASE WHEN NEW.{_STAGE} THEN NOT EXISTS
            (SELECT 1 FROM ordinary_stage_proof WHERE id=NEW.id AND raw<>certified)
        ELSE EXISTS (SELECT 1 FROM ordinary_stage_proof WHERE id=NEW.id) END;"""
_RETIRE = """
    DELETE FROM ordinary_stage_proof WHERE id=OLD.id;
    SELECT RAISE(ABORT,'stage retirement failed')
        WHERE EXISTS (SELECT 1 FROM ordinary_stage_proof WHERE id=OLD.id);"""
_DDL = (
    """CREATE TABLE ordinary_stage_proof (
    id INTEGER PRIMARY KEY,
    raw INTEGER NOT NULL DEFAULT 1 CHECK(raw IN (0,1)),
    certified INTEGER NOT NULL DEFAULT 0 CHECK(certified IN (0,1)),
    invalid INTEGER NOT NULL DEFAULT 1 CHECK(invalid IN (0,1)),
    result_key BLOB, attempt_key BLOB, binding_key BLOB, sid BLOB,
    task_cell BLOB, task_json BLOB, agent_cell BLOB, agent_json BLOB,
    state INTEGER GENERATED ALWAYS AS (CASE WHEN raw=certified THEN invalid ELSE 2 END) VIRTUAL
) WITHOUT ROWID""",
    'CREATE TABLE ordinary_stage_ready (version INTEGER PRIMARY KEY CHECK(version=1)) WITHOUT ROWID',
    'CREATE INDEX ordinary_stage_state ON ordinary_stage_proof(state,id)',
    *(f'CREATE INDEX ordinary_stage_{key} ON ordinary_stage_proof(state,{key})' for key in _KEYS),
    *(f'CREATE INDEX ordinary_stage_{a}_{t} ON ordinary_stage_proof(state,sid,{a},{t})'
      for a, t in _PAIRS),
    _trigger('insert', 'AFTER INSERT ON audit_log', _DESTINATION),
    _trigger('update', 'AFTER UPDATE ON audit_log', _RETIRE.replace('id=OLD.id', 'id=OLD.id AND OLD.id<>NEW.id')
             + _DESTINATION),
    _trigger('delete', 'AFTER DELETE ON audit_log', _RETIRE),
    _trigger('new', 'BEFORE INSERT ON ordinary_stage_proof', f"""
    SELECT RAISE(ABORT,'stage insertion refused')
        WHERE NEW.raw=NEW.certified OR EXISTS (SELECT 1 FROM ordinary_stage_proof WHERE id=NEW.id)
        OR NOT EXISTS (SELECT 1 FROM audit_log WHERE id=NEW.id AND {_STAGE});"""),
    _trigger('forget', 'BEFORE DELETE ON ordinary_stage_proof', f"""
    SELECT RAISE(ABORT,'stage still present')
        WHERE EXISTS (SELECT 1 FROM audit_log WHERE id=OLD.id AND {_STAGE});"""),
    _trigger('identity', 'BEFORE UPDATE ON ordinary_stage_proof', """
    SELECT RAISE(ABORT,'stage identity changed') WHERE NEW.id<>OLD.id;"""),
    _trigger('dirty', 'BEFORE UPDATE OF raw ON ordinary_stage_proof', """
    SELECT RAISE(ABORT,'stage dirty bit refused') WHERE NEW.raw<>1-OLD.certified;"""),
    # UPDATE OF is significant. SQLite need not even resolve the private
    # function when a plain writer runs an invalidation.
    _trigger('certify', f'BEFORE UPDATE OF certified,{_COLUMNS} ON ordinary_stage_proof', f"""
    SELECT RAISE(ABORT,'stage certification refused')
        WHERE OLD.raw=OLD.certified OR NEW.raw<>OLD.raw OR NEW.raw<>NEW.certified
        OR (SELECT ordinary_stage_matches({_CELLS},{','.join('NEW.' + k for k in _FIELDS)})
            FROM audit_log WHERE id=OLD.id AND {_STAGE}) IS NOT 1;"""),
    _trigger('seal', 'BEFORE INSERT ON ordinary_stage_ready', f"""
    SELECT RAISE(ABORT,'incomplete stage coverage')
        WHERE EXISTS (SELECT 1 FROM ordinary_stage_ready)
        OR EXISTS (SELECT 1 FROM audit_log AS a INDEXED BY idx_audit_log_action
                   LEFT JOIN ordinary_stage_proof AS p ON p.id=a.id
                   WHERE a.{_STAGE} AND (p.id IS NULL OR p.raw<>p.certified))
        OR EXISTS (SELECT 1 FROM ordinary_stage_proof AS p
                   WHERE NOT EXISTS (SELECT 1 FROM audit_log WHERE id=p.id AND {_STAGE}));"""),
    *(_trigger('ready_' + op.lower(), f'BEFORE {op} ON ordinary_stage_ready',
               "    SELECT RAISE(ABORT,'sealed stage coverage');") for op in ('UPDATE', 'DELETE')),
)


# SQLite retains these literal statements. Check type, name, target and
# declaration together. No reference is constructed from observed SQL.
def _object(sql: str) -> tuple[str, str, str, str]:
    _, kind, name, *_ = sql.split()
    target = name if kind == 'TABLE' else sql.split(' ON ', 1)[1].split()[0].split('(')[0]
    return kind.lower(), name, target, sql


_EXPECTED = frozenset(map(_object, _DDL))
_MAX_DDL = max(len(sql) for sql in _DDL)


def _check(condition: bool) -> None:
    if not condition:
        raise sqlite3.IntegrityError('ordinary_stage_lookup_invalid')


def installed(conn: sqlite3.Connection, *, budget: Any = None) -> bool:
    """Distinguish genuine absence from an unsealed, altered or shadowed extension."""
    _check(conn.in_transaction)
    found = set()
    for schema in ('main', 'temp'):
        # Bound returned metadata independently of unrelated DDL size. A
        # reference from a foreign view, trigger or FK is not an owned object.
        query = f"""SELECT type,name,tbl_name,sql FROM {schema}.sqlite_schema
            WHERE instr(lower(name),'ordinary_stage_') OR instr(lower(tbl_name),'ordinary_stage_')
               OR instr(lower(sql),'ordinary_stage_')
               OR (lower(tbl_name)='audit_log' AND (type='trigger' OR '{schema}'='temp'))"""
        if budget is not None:
            budget.step()
        with closing(conn.cursor()) as cursor:
            cursor.row_factory = None
            cursor.execute(f"""SELECT count(*),coalesce(max(length(CAST(name AS BLOB))+
                length(CAST(tbl_name AS BLOB))+coalesce(length(CAST(sql AS BLOB)),0)),0)
                FROM ({query})""")
            count, width = cursor.fetchone()
            _check(count <= len(_EXPECTED) and width <= 2 * (_MAX_DDL + 256))
            if not count:
                continue
            _check(schema == 'main')
            if budget is not None:
                budget.reserve(count * (512 + width * 4))
                budget.work(2 * count + 1)
            cursor.execute(query)
            for row in cursor:
                if budget is not None:
                    budget.candidate()
                _check(row in _EXPECTED)
                found.add(row)
    if not found:
        return False
    _check(found == _EXPECTED)
    if budget is not None:
        budget.candidate()
        budget.step()
    with closing(conn.execute('SELECT version FROM main.ordinary_stage_ready LIMIT 2')) as rows:
        _check([row[0] for row in rows] == [1])
    return True


def key(value: object) -> bytes | None:
    # No collation, hashing, Unicode folding or numeric affinity. An escaped
    # unpaired surrogate cannot collide with any other Python string.
    return value.encode('utf-8', 'surrogatepass') if type(value) is str else None


def _project(cells: tuple, encoding: str) -> tuple:
    try:
        tk, t, ak, a, pk, p = cells
        if tk != 'text' or ak != 'text' or pk not in ('text', 'blob') or None in (t, a, p):
            raise ValueError('invalid stage storage')
        payload = decode_authority_policy_v2_json(p if pk == 'blob' else p.decode(encoding))
        result = payload['result_id']
        if type(result) is not int:
            raise ValueError('invalid result')
        return (0, str(result).encode('ascii'), key(payload.get('attempt_id')), key(payload.get('binding_id')),
                key(payload.get('manager_session_id')), key(t.decode(encoding)), key(payload.get('root_task_id')),
                key(a.decode(encoding)), key(payload.get('manager_agent')))
    except (KeyError, ValueError, RecursionError):
        return (1,) + (None,) * (len(_FIELDS) - 1)


def register(conn: sqlite3.Connection) -> None:
    with closing(conn.execute('PRAGMA main.encoding')) as rows:
        encoding = rows.fetchone()[0]

    def matches(*args: Any) -> int:
        return int(_project(args[:6], encoding) == args[6:])

    conn.create_function('ordinary_stage_matches', 6 + len(_FIELDS), matches)


def promote(conn: sqlite3.Connection, audit_id: int) -> None:
    """Read back actual stored types and bytes and certify exactly one current row."""
    _check(conn.in_transaction)
    with closing(conn.cursor()) as c:
        c.row_factory = None
        c.execute('PRAGMA main.encoding')
        encoding = c.fetchone()[0]
        c.execute(f'SELECT {_CELLS} FROM main.audit_log WHERE id=? AND {_STAGE}', (audit_id,))
        cells = c.fetchone()
        _check(cells is not None)
        fields = _project(cells, encoding)
        assignments = ','.join(name + '=?' for name in _FIELDS)
        c.execute(f'UPDATE main.ordinary_stage_proof SET certified=raw,{assignments} '
                  'WHERE id=? AND raw<>certified', (*fields, audit_id))
        _check(c.rowcount == 1)
        c.execute(f'SELECT {_COLUMNS} FROM main.ordinary_stage_proof WHERE id=? AND raw=certified', (audit_id,))
        _check(c.fetchone() == fields)


def install(conn: sqlite3.Connection) -> None:
    if installed(conn):
        return
    for sql in _DDL:
        conn.execute(sql).close()
    with closing(conn.execute(f'SELECT id FROM main.audit_log INDEXED BY idx_audit_log_action '
                              f'WHERE {_STAGE} ORDER BY id')) as stream:
        for row in stream:
            conn.execute('INSERT INTO main.ordinary_stage_proof(id) VALUES (?)', (row[0],)).close()
            promote(conn, row[0])
    conn.execute('INSERT INTO main.ordinary_stage_ready VALUES (1)').close()
    _check(installed(conn))


def probes(task_id: str, agent: str, session: str, result_id: int, attempt_id: str,
           binding_id: str) -> Iterator[tuple[str, tuple]]:
    """The same disjunction as authenticated_omitted_result, one complete seek per arm."""
    table = 'SELECT 1 FROM main.ordinary_stage_proof INDEXED BY ordinary_stage_'
    yield table + 'state WHERE state=1 LIMIT 1', ()
    for column, value in zip(_KEYS, (str(result_id).encode('ascii'), key(attempt_id), key(binding_id)), strict=True):
        yield table + f'{column} WHERE state=0 AND {column}=? LIMIT 1', (value,)
    target = (key(session), key(agent), key(task_id))
    for actor, task in _PAIRS:
        yield table + f'{actor}_{task} WHERE state=0 AND sid=? AND {actor}=? AND {task}=? LIMIT 1', target
