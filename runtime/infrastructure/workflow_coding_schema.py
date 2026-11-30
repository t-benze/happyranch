"""Unchanged coding DDL beside supported document layouts and closed histories.

Complete setup/import/mapping/settings/start/native/return/cancellation readers
share their original allowance, including metadata paths. Structural recognition
is separate from history reconstruction, with no recursive acceptance or live
whole-org SQL equality. This module grants no repository or current authority.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, closing
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from runtime.workflows.coding_authority_history import _Budget
    from runtime.workflows.coding_start_history import QueuedStorage

# Accepted TASK10693 step34: 3987 UTF8 bytes, SHA256
# 2c4b556671ef76582cdcbaed1e68d8575d9648ce29773f52c3d947ceaeeb0d70.
CANONICAL_WORKFLOW_CODING_DDL = """\
CREATE TABLE workflow_coding_mappings (
  id TEXT PRIMARY KEY,
  org_slug TEXT NOT NULL,
  release_identity TEXT NOT NULL CHECK(release_identity='release/happyranch/coding'),
  generation INTEGER NOT NULL CHECK(typeof(generation)='integer' AND generation>0),
  principal TEXT NOT NULL,
  operation_key TEXT NOT NULL,
  request_digest TEXT NOT NULL,
  mapping_bytes BLOB NOT NULL CHECK(typeof(mapping_bytes)='blob' AND length(mapping_bytes) BETWEEN 1 AND 1048576),
  mapping_digest TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  UNIQUE(org_slug,release_identity,generation),
  UNIQUE(org_slug,principal,operation_key)
);
CREATE TABLE workflow_coding_runs (
  instance_id TEXT PRIMARY KEY REFERENCES workflow_instances(id),
  mapping_id TEXT NOT NULL REFERENCES workflow_coding_mappings(id),
  cas_version INTEGER NOT NULL CHECK(typeof(cas_version)='integer' AND cas_version>0),
  current_revision INTEGER NOT NULL CHECK(typeof(current_revision)='integer' AND current_revision BETWEEN 0 AND 3),
  state TEXT NOT NULL CHECK(state IN ('development','code_review','qa','manager_closeout','held','complete','cancelled')),
  current_attempt_id TEXT REFERENCES workflow_coding_attempts(id),
  last_event_id TEXT REFERENCES workflow_coding_events(id),
  UNIQUE(instance_id,current_attempt_id)
);
CREATE TABLE workflow_coding_attempts (
  id TEXT PRIMARY KEY,
  instance_id TEXT NOT NULL REFERENCES workflow_coding_runs(instance_id),
  revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision BETWEEN 1 AND 3),
  stage TEXT NOT NULL CHECK(stage IN ('development','code_review','qa','manager_closeout')),
  attempt_sequence INTEGER NOT NULL CHECK(typeof(attempt_sequence)='integer' AND attempt_sequence>0),
  assignment_generation INTEGER NOT NULL CHECK(typeof(assignment_generation)='integer' AND assignment_generation>0),
  predecessor_id TEXT REFERENCES workflow_coding_attempts(id),
  task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id),
  principal TEXT NOT NULL,
  session_id TEXT,
  result_id INTEGER UNIQUE REFERENCES task_results(id),
  submission_id TEXT REFERENCES workflow_submissions(id),
  review_request_id TEXT UNIQUE REFERENCES workflow_review_requests(id),
  state TEXT NOT NULL CHECK(state IN ('queued','claimed','running','uncertain','blocked','failed','completed','cancelled','superseded')),
  scope_bytes BLOB NOT NULL CHECK(typeof(scope_bytes)='blob' AND length(scope_bytes) BETWEEN 1 AND 1048576),
  scope_digest TEXT NOT NULL UNIQUE,
  UNIQUE(instance_id,revision,stage,attempt_sequence),
  UNIQUE(instance_id,stage,assignment_generation),
  CHECK(predecessor_id IS NULL OR predecessor_id!=id)
);
CREATE TABLE workflow_coding_events (
  id TEXT PRIMARY KEY,
  instance_id TEXT NOT NULL REFERENCES workflow_coding_runs(instance_id),
  event_seq INTEGER NOT NULL CHECK(typeof(event_seq)='integer' AND event_seq>0),
  attempt_id TEXT REFERENCES workflow_coding_attempts(id),
  org_slug TEXT NOT NULL,
  principal TEXT NOT NULL,
  operation_key TEXT NOT NULL,
  request_digest TEXT NOT NULL,
  event_kind TEXT NOT NULL CHECK(event_kind IN ('run_started','stage_queued','session_bound','launch_reserved','launch_observed','artifact_staged','review_staged','callback_recorded','terminal_recorded','advance','return','replacement','held','paused','resumed','cancelled','ci_observed','merge_reserved','merge_observed','contribution_recorded','host_reconciled','cleanup_settled','manager_completed','manager_control_queued','manager_control_session_bound','manager_control_launch_reserved','manager_control_launch_observed','manager_control_selected','manager_control_callback_recorded','manager_control_terminal_recorded','manager_control_cleanup_settled','manager_control_settled')),
  previous_digest TEXT,
  event_bytes BLOB NOT NULL CHECK(typeof(event_bytes)='blob' AND length(event_bytes) BETWEEN 1 AND 16777216),
  event_digest TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  UNIQUE(instance_id,event_seq),
  UNIQUE(org_slug,principal,operation_key)
);
"""

CODING_TABLES = (
    'workflow_coding_mappings', 'workflow_coding_runs',
    'workflow_coding_attempts', 'workflow_coding_events',
)


# One finite inventory drives scalar, decoded and incomplete-envelope checks.
# release-input@1 is shared source provenance, NOT a coding discriminator.
CODING_PREFIXES = {
    'format': ('workflow-coding-', 'workflow-coding@', 'workflow-code-change@'),
    'compiler_pin': ('workflow-coding-',),
    'validator_pin': ('workflow-coding-',),
    'source_pin': ('workflow-coding-',),
    'action': ('coding_',),
}
CODING_VALUES = {
    'owner': ('coding',),
    'registrar': ('builtin:coding-v1',),
    'format': ('coding-scope@1', 'coding-replacement-selection@1'),
    'source_pin': ('coding-capability-issuer@1',),
    'kind': ('code-change',),
    'artifact_kind': ('code-change',),
    'source_kind': ('coding-manager-result',),
    'business_purpose': ('coding-replacement-selection@1',),
    'action': ('workflow_start',),
    'identity': ('release/happyranch/coding',),
    'release_identity': ('release/happyranch/coding',),
    'namespace': ('release/happyranch',),
}
CODING_NAMESPACE_COLUMNS = ('namespace', 'authority_namespace', 'org_namespace')


def has_coding_schema_objects(conn: sqlite3.Connection) -> bool:
    """Detect the reserved family regardless of object kind, spelling or rows.

    tbl_name also covers indexes/triggers with unrelated names on coding tables.
    This is a validation trigger, never a filtered schema compatibility reader.
    """
    return any(str(name).casefold().startswith('workflow_coding_')
               or str(name).casefold() == 'workflow_coding'
               for row in conn.execute('SELECT name,tbl_name FROM sqlite_schema')
               for name in row)


def _validate_coding_dependencies(conn: sqlite3.Connection) -> None:
    """Needed native storage contracts, independent of unrelated native DDL.

    Workflow parents and every transitive key/constraint are compared against
    literal supported F/E/G/H/I/J definitions by _read_structure. Native rows
    keep their existing typed/semantic ownership readers. Here even empty
    storage must provide their real columns and parent keys; task ALTER order
    and unrelated native tables are deliberately not a coding prerequisite.
    """
    from runtime.workflows.coding_source_history import (
        _TASK_COLUMNS, _TASK_TYPES, _RESULT_COLUMNS, _RESULT_TYPES,
        _AUDIT_COLUMNS, _AUDIT_TYPES,
    )
    contracts = {
        'tasks': (_TASK_COLUMNS, _TASK_TYPES, 'id'),
        'task_results': (_RESULT_COLUMNS, _RESULT_TYPES, 'id'),
        'audit_log': (_AUDIT_COLUMNS, _AUDIT_TYPES, 'id'),
        'org_settings': (('section', 'value_json', 'updated_at', 'updated_by'),
                         (('text',), ('text',), ('text',), ('null', 'text')), 'section'),
        'work_hours': (('agent_name', 'status'), (('text',), ('text',)), 'id'),
    }
    for table, (columns, types, primary) in contracts.items():
        objects = [tuple(row) for row in conn.execute(
            'SELECT type,name,sql FROM sqlite_schema WHERE lower(name)=?', (table,))]
        if len(objects) != 1 or objects[0][:2] != ('table', table):
            raise ValueError('workflow_coding_shared_schema_mismatch: ' + table)
        metadata = {row[1]: tuple(row) for row in conn.execute(f'PRAGMA table_xinfo("{table}")')}
        keys = [name for name, row in metadata.items() if row[5]]
        if keys != [primary]:
            raise ValueError('workflow_coding_shared_key_mismatch: ' + table)
        for name, allowed in zip(columns, types, strict=True):
            row = metadata.get(name)
            declared = next(kind.upper() for kind in allowed if kind != 'null')
            if (row is None or row[2].upper() != declared or row[6] != 0
                    or ('null' not in allowed and name != primary and row[3] != 1)):
                raise ValueError('workflow_coding_shared_column_mismatch: ' + table)
        if table in ('task_results', 'audit_log'):
            if metadata[primary][2].upper() != 'INTEGER' or 'AUTOINCREMENT' not in objects[0][2].upper():
                raise ValueError('workflow_coding_shared_integer_key_required: ' + table)


def _coding_scalar(key: str, value: object, *, incomplete: bool = False) -> bool:
    """Reserved values only in typed fields; ID/name/prose mentions grant nothing."""
    if isinstance(value, bytes):
        value = value.decode('utf8', errors='replace')
    if not isinstance(value, str):
        return False
    if ((key == 'format' and value.casefold().startswith('workflow-coding-builtin-registration'))
            or (key == 'registrar' and value.casefold().startswith('builtin:coding-v'))):
        return True
    if key == 'action' and value.lower().startswith('coding_'):
        return True  # Preserve the former scalar audit LIKE discriminator.
    if key in CODING_NAMESPACE_COLUMNS:
        key = 'namespace'
        parts = value.split('/')
        if (len(parts) >= 3 and parts[0] == 'org' and parts[1]
                and (parts[2] == 'coding-setup' or (incomplete and parts[2]
                     and 'coding-setup'.startswith(parts[2])))):
            return True
    prefixes = CODING_PREFIXES.get(key, ())
    values = CODING_VALUES.get(key, ())
    return (value.startswith(prefixes) or value in values
            or (incomplete and any(item.startswith(value) for item in (*prefixes, *values))))


def _coding_value(value: object, budget: _Budget | None) -> bool:
    """Recognize reserved typed metadata, not mentions in document prose."""
    if budget is not None:
        budget.step()
    if isinstance(value, dict):
        for key, item in value.items():
            if budget is not None:
                budget.step()
                for text in (key, item):
                    if isinstance(text, str):
                        for _ in text:
                            budget.step()
            if _coding_scalar(key, item) or _coding_value(item, budget):
                return True
    if isinstance(value, list):
        return any(_coding_value(item, budget) for item in value)
    return False


def _metadata_string(text: str, start: int, budget: _Budget | None) -> tuple[str, int, bool]:
    """Consume ONE JSON string without mistaking its prose for object members.

    Decode escaped keys/values even if the containing object never closes.
    On an invalid/truncated escape retain its decoded prefix and consume the
    rest of that string; absence of complete JSON never erases a discriminator.
    This lexer is not a retained-family validity reader.
    """
    if budget is not None:
        budget.step()  # opening quote
    parts: list[str] = []
    index = start + 1
    valid = True
    escapes = {'"': '"', '\\': '\\', '/': '/', 'b': '\b', 'f': '\f',
               'n': '\n', 'r': '\r', 't': '\t'}
    while index < len(text):
        if budget is not None:
            budget.step()
        char = text[index]
        index += 1
        if char == '"':
            return ''.join(parts), index, valid
        if char == '\\':
            if index == len(text):
                break
            if budget is not None:
                budget.step()
            escape = text[index]
            index += 1
            if escape == 'u':
                digits = text[index:index + 4]
                if budget is not None:
                    for _ in digits:
                        budget.step()
                if len(digits) == 4 and all(digit in '0123456789abcdefABCDEF' for digit in digits):
                    if valid:
                        parts.append(chr(int(digits, 16)))
                    index += 4
                else:
                    valid = False
            elif escape in escapes:
                if valid:
                    parts.append(escapes[escape])
            else:
                valid = False
        elif ord(char) < 32:
            valid = False
        elif valid:
            parts.append(char)
    return ''.join(parts), index, False


def _malformed_coding_value(text: str, budget: _Budget | None) -> bool:
    """Visit every lexical member, including duplicate and unclosed objects.

    Only structured envelopes participate. Quoted document prose is consumed
    as one string, never searched for embedded JSON snippets or coding words.
    The same finite scalar inventory handles every successful-decoder family.
    """
    index = 0
    while index < len(text) and text[index] in ' \t\r\n\ufeff':
        if budget is not None:
            budget.step()
        index += 1
    if budget is not None:
        budget.step()
    if index == len(text) or text[index] not in '{[':
        return False
    while index < len(text):
        if budget is not None:
            budget.step()
        if text[index] != '"':
            index += 1
            continue
        key, index, key_complete = _metadata_string(text, index, budget)
        following = index
        while following < len(text) and text[following] in ' \t\r\n':
            if budget is not None:
                budget.step()
            following += 1
        if not key_complete or following == len(text) or text[following] != ':':
            continue
        following += 1
        while following < len(text) and text[following] in ' \t\r\n':
            if budget is not None:
                budget.step()
            following += 1
        if following < len(text) and text[following] == '"':
            item, index, complete = _metadata_string(text, following, budget)
            if _coding_scalar(key, item, incomplete=not complete):
                return True
    return False


def _refuse_coding_metadata(raw: object, *, location: str, budget: _Budget | None,
                           sequential: dict | None = None, result_id: int | None = None,
                           recognition_budget: _Budget | None = None) -> None:
    def original() -> None:
        # None is ordinary discrimination, independent of mapping/queued enrollment.
        # Selected coding rows pass their enclosing budget unchanged, including fallback.
        if not isinstance(raw, (bytes, str)):
            return  # Existing retained-family readers check their required types.
        if len(raw) > 16777216:
            raise ValueError(f'workflow_coding_boundary_scan_bound: {location}')
        try:
            # Check EVERY duplicate-key value; later document values cannot erase
            # a reserved value even when the outer object subsequently truncates.
            def pairs(items: list[tuple[str, object]]) -> dict:
                if budget is not None:
                    budget.step()  # also account for empty objects
                result = {}
                for key, value in items:
                    if budget is not None:
                        budget.step()  # duplicate members and dict construction
                        for text in (key, value):
                            if isinstance(text, str):
                                for _ in text:
                                    budget.step()
                    if _coding_scalar(key, value) or _coding_value(value, budget):
                        raise ValueError(f'workflow_coding_data_unsupported: {location}; complete family reader required')
                    result[key] = value
                return result
            value = json.loads(raw, object_pairs_hook=pairs)
            if _coding_value(value, budget):
                raise ValueError(f'workflow_coding_data_unsupported: {location}; complete family reader required')
        except (UnicodeError, json.JSONDecodeError):
            # Mirror JSON's supported UTF8/16/32 input encodings even when the
            # envelope truncates. A malformed byte envelope cannot lose its family
            # merely because the successful decoder would recognize its encoding.
            text = raw.decode(json.detect_encoding(raw), errors='replace') if isinstance(raw, bytes) else raw
            if _malformed_coding_value(text, budget):
                raise ValueError(f'workflow_coding_data_unsupported: {location}; malformed coding metadata') from None
            return  # Family discrimination only, never a legacy validity PASS.
        except RecursionError as exc:
            raise ValueError(f'workflow_coding_boundary_scan_bound: {location}') from exc
    try:
        original()
    except ValueError as exc:
        if not str(exc).startswith('workflow_coding_data_unsupported:'):
            raise
        from runtime.workflows.sequential_start_metadata import recognized_start
        if recognized_start(raw, location=location, result_id=result_id, sequential=sequential,
                            budget=recognition_budget if budget is None else budget, reserved=_coding_scalar):
            return None
        raise


@dataclass(frozen=True)
class _CodingInventory:
    """Local result of complete validation, never an accepted caller input.

    Consume only in the enclosing connection/org/read interval, before writes.
    Public readers discard this result; no cross-snapshot cache is installed.
    """

    budget: _Budget
    release: object | None
    imported: object | None
    mappings: object | None
    queued: QueuedStorage


def validate_coding_data(conn: sqlite3.Connection, *, layout: str,
                         expected_org_slug: str | None = None) -> None:
    _read_coding_data(conn, layout=layout, expected_org_slug=expected_org_slug)


def _read_coding_data(conn: sqlite3.Connection, *, layout: str,
                      expected_org_slug: str | None,
                      budget: _Budget | None = None) -> _CodingInventory | None:
    # Own a coherent snapshot only when the caller has none. Central callers
    # have already recognized the complete schema; no recursive schema read.
    if budget is not None:
        from runtime.workflows.coding_authority_history import _Budget
        if type(budget) is not _Budget:
            raise ValueError('workflow_coding_data_invalid_budget')
    owned = not conn.in_transaction
    if owned:
        conn.execute('BEGIN')
    try:
        inventory = _validate_coding_data(conn, layout=layout, expected_org_slug=expected_org_slug,
                                          budget=budget)
    finally:
        if owned:
            conn.rollback()
    return inventory


def _coding_metadata_candidate(raw: object, *, location: str) -> bool:
    """Ordinary discrimination only; a candidate still needs bounded acquisition."""
    try:
        _refuse_coding_metadata(raw, location=location, budget=None)
    except ValueError as exc:
        if str(exc).startswith('workflow_coding_data_unsupported:'):
            return True
        raise
    return False


def _read_retained_coding(conn: sqlite3.Connection, *, expected_org_slug: str | None,
                          budget: _Budget | None = None) -> _CodingInventory | None:
    """Generic dormant integrity and unsupported-data refusal, without old replay.

    The enclosing reader owns the admitted layout and snapshot. Current native
    source recognition uses the same authenticated sequential rows and retained
    allowance; positive old operational facts never become an EMPTY result.
    """
    from runtime.infrastructure.workflow_schema import _sequential_validated_rows
    from runtime.workflows.coding_authority_history import _Budget, _bounded_rows
    from runtime.workflows.coding_source_history import _RESULT_COLUMNS, _RESULT_TYPES, _AUDIT_COLUMNS, _AUDIT_TYPES
    from runtime.workflows.coding_start_history import QueuedStorage, _sequential_completion_audit

    if not conn.in_transaction or (budget is not None and type(budget) is not _Budget):
        raise ValueError('workflow_coding_data_invalid_budget')
    coding = has_coding_schema_objects(conn)
    if coding:
        _validate_coding_dependencies(conn)
    enclosing_budget = budget
    budget = (_Budget() if budget is None else budget) if coding and expected_org_slug is not None else None
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if 'org_settings' in tables and conn.execute(
            "SELECT 1 FROM org_settings WHERE section='coding' LIMIT 1").fetchone() is not None:
        raise ValueError('workflow_coding_data_unsupported: org_settings.coding')
    for table in ('workflow_coding_mappings', 'workflow_coding_runs',
                  'workflow_coding_attempts', 'workflow_coding_events'):
        if table in tables and conn.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone() is not None:
            raise ValueError('workflow_coding_data_unsupported: ' + table)
    sequential = _sequential_validated_rows(conn)
    storage, sources = QueuedStorage(), {}
    dormant = {'workflow_template_identities', 'workflow_template_drafts',
               'workflow_template_versions', 'workflow_template_identity_versions'}
    for table in sorted(tables):
        if not (table.startswith('workflow_') or table in ('tasks', 'task_results')):
            continue
        columns = [row[1] for row in conn.execute(f'PRAGMA table_xinfo("{table}")')]
        scalar = [name for name in columns if name in CODING_PREFIXES
                  or name in CODING_VALUES or name in CODING_NAMESPACE_COLUMNS]
        structured = [name for name in columns
                      if (name.endswith(('_bytes', '_json')) or name in ('payload', 'author_principal', 'published_by'))
                      and name not in ('submission_bytes', 'candidate_bytes')]
        selected = columns if table.startswith('workflow_') else list(dict.fromkeys((*scalar, *structured)))
        if not selected:
            continue
        keys = tuple(row[1] for row in sorted(conn.execute(f'PRAGMA table_xinfo("{table}")'),
                                             key=lambda row: row[5]) if row[5])
        expected_rows = {}
        for expected in sequential.get(table, ()):
            if budget is not None:
                budget.step()
            expected_rows[tuple((type(expected[key]), expected[key]) for key in keys)] = expected
        with ExitStack() as scans:
            if budget is not None and table.startswith('workflow_'):
                rows = scans.enter_context(closing(_bounded_rows(conn, table, tuple(selected),
                    _coding_column_masks(table, tuple(selected)), budget, with_rowid=True)))
            else:
                rows = scans.enter_context(closing(conn.execute(
                    'SELECT rowid,' + ','.join('"' + name + '"' for name in selected) + ' FROM "' + table + '"')))
            for rowid, *values in rows:
                values = values[:len(selected)]
                data = dict(zip(selected, values, strict=True))
                if table in sequential:
                    expected = expected_rows.get(tuple((type(data[key]), data[key]) for key in keys))
                    if (expected is None or data.keys() != expected.keys()
                            or any(type(data[key]) is not type(value) or data[key] != value
                                   for key, value in expected.items())):
                        raise ValueError('workflow_seq_legacy_row_mismatch')
                    if budget is not None:
                        for _ in data:
                            budget.step()
                    continue
                # Dormant immutable capsules receive canonical byte/hash/link
                # checks in _validate_source_data, never retired release grammar.
                if table in dormant:
                    continue
                for column, raw in data.items():
                    if column not in scalar and column not in structured:
                        continue
                    candidate = (_coding_scalar(column, raw) if column in scalar else
                                 _coding_metadata_candidate(raw, location=table + '.' + column))
                    if not table.startswith('workflow_') and not candidate:
                        continue  # Ordinary native history keeps its uncharged discriminator.
                    if not table.startswith('workflow_') and budget is not None and candidate:
                        acquired, = _bounded_rows(conn, table, (column,), _coding_column_masks(table, (column,)),
                            budget, where='rowid=?', args=(rowid,), maximum=1)
                        raw = acquired[0]
                    if budget is not None:
                        budget.step()
                    if column in scalar:
                        if _coding_scalar(column, raw):
                            raise ValueError('workflow_coding_data_unsupported: ' + table + '.' + column)
                    else:
                        decision = table == 'task_results' and column == 'decision_json'
                        _refuse_coding_metadata(raw, location=table + '.' + column, budget=budget,
                            recognition_budget=enclosing_budget if decision else None,
                            sequential=sequential if decision else None, result_id=rowid if decision else None)
                        if decision and candidate and budget is not None:
                            row, = _bounded_rows(conn, table, _RESULT_COLUMNS, _RESULT_TYPES, budget,
                                where='id=?', args=(rowid,), maximum=1)
                            from runtime.workflows.sequential_start_metadata import _reserve
                            _reserve(budget, 512)
                            sources[rowid] = dict(zip(_RESULT_COLUMNS, row[:len(_RESULT_COLUMNS)], strict=True))
    if 'audit_log' in tables:
        with closing(conn.execute("SELECT rowid,action,payload FROM audit_log WHERE action IN "
                "(SELECT action FROM (SELECT DISTINCT action FROM audit_log) WHERE "
                "substr(lower(action),1,7)='coding_' OR action IN ('completion_report','org_config_write'))")) as audits:
            for row in audits:
                rowid, action, raw = row
                if action.lower().startswith('coding_'):
                    raise ValueError('workflow_coding_data_unsupported: audit_log.action')
                if not _coding_metadata_candidate(raw, location='audit_log.payload'):
                    continue
                if budget is not None:
                    acquired, = _bounded_rows(conn, 'audit_log', _AUDIT_COLUMNS, _AUDIT_TYPES, budget,
                        where='id=?', args=(rowid,), maximum=1)
                    audit = dict(zip(_AUDIT_COLUMNS, acquired[:len(_AUDIT_COLUMNS)], strict=True))
                    if action == 'completion_report' and _sequential_completion_audit(audit, sources, budget):
                        from runtime.workflows.sequential_start_metadata import _reserve
                        _reserve(budget, 40 * sum(len(v) for v in audit.values() if type(v) in (str, bytes)) + 8192)
                        storage.add('audit_log', audit)
                        continue
                    raw = audit['payload']
                _refuse_coding_metadata(raw, location='audit_log.payload', budget=budget)
    return _CodingInventory(budget, None, None, None, storage) if budget is not None else None

def _coding_scan_rows(conn: sqlite3.Connection, table: str, columns: list[str], *,
                      where: str, args: tuple, ordered: bool) -> Iterator[tuple | sqlite3.Row]:
    """Scan non-audit metadata with original fetch/type/UTF8 failures."""
    quoted = '"' + table.replace('"', '""') + '"'
    projection = ','.join('"' + name.replace('"', '""') + '"' for name in columns)
    query = ('SELECT rowid' + (',' + projection if projection else '')
             + ' FROM ' + quoted + where + (' ORDER BY rowid' if ordered else ''))
    cursor = conn.execute(query, args)
    try:
        yield from cursor
    finally:
        cursor.close()


def _coding_candidate_rows(conn, table, columns, allowed, budget, *, scalar,
                           structured, keys, known):
    """Locate independently expected rows and reserved metadata, never admit by ID.

    Ordinary shared history keeps its preceding unbounded discriminator. Known
    coding rows bypass ONLY that ordinary scan; all coding candidates
    are freshly acquired with the original bounded cell gates and shared budget.
    """
    from runtime.workflows.coding_authority_history import _bounded_rows
    key_names = ['"' + key.replace('"', '""') + '"' for key in keys]
    key_sql = '(' + ','.join(key_names) + ')' if len(keys) > 1 else key_names[0]
    placeholders = '(' + ','.join('?' for _ in keys) + ')' if len(keys) > 1 else '?'
    for identity in known:
        selected = list(_bounded_rows(conn, table, tuple(columns), allowed, budget,
            where=key_sql + '=' + placeholders, args=tuple(value for _, value in identity),
            maximum=1, with_rowid=True))
        if len(selected) != 1:
            raise ValueError('workflow_coding_expected_row_missing')
        row = selected[0]
        yield (row[0], True, *row[1:len(columns) + 1])
    metadata = list(dict.fromkeys((*scalar, *structured)))
    predicates, args = [], ()
    if known:
        predicates.append('(' + ' OR '.join(name + ' IS NULL' for name in key_names)
                          + ' OR ' + key_sql + ' NOT IN ('
                          + ','.join(placeholders for _ in known) + '))')
        args += tuple(value for identity in known for _, value in identity)
    where = ' WHERE ' + ' AND '.join(predicates) if predicates else ''
    with closing(_coding_scan_rows(conn, table, metadata, where=where, args=args, ordered=True)) as scan:
        for rowid, *values in scan:
            candidate = any(_coding_scalar(name, raw) if name in scalar else
                            _coding_metadata_candidate(raw, location=f'{table}.{name}')
                            for name, raw in zip(metadata, values, strict=True))
            if not candidate:
                yield (rowid, False, None)  # ordinary prefix observation, not a coding row
                continue
            with closing(_bounded_rows(conn, table, tuple(columns), allowed, budget,
                    where='rowid=?', args=(rowid,), maximum=1, with_rowid=True)) as candidates:
                yield from ((row[0], False, *row[1:len(columns) + 1]) for row in candidates)


def _coding_column_masks(table: str, selected_columns: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    # Bind the unchanged specialized storage classes to canonical names. The
    # discriminator and full native comparison can select different projections.
    contracts = {
        'workflow_coding_mappings': {
            'id': ('text',), 'org_slug': ('text',), 'release_identity': ('text',),
            'generation': ('integer',), 'principal': ('text',), 'operation_key': ('text',),
            'request_digest': ('text',), 'mapping_bytes': ('blob',),
            'mapping_digest': ('text',), 'created_at': ('text',),
        },
        'workflow_authorization_revisions': {
            'id': ('text',), 'namespace': ('text',), 'revision': ('integer',),
            'authority_bytes': ('blob',), 'authority_digest': ('text',),
            'source_pin': ('text',), 'created_at': ('text',),
        },
        'workflow_admission_records': {
            'id': ('text',), 'namespace': ('text',), 'generation': ('integer',),
            'request_digest': ('text',), 'admitted_by': ('text',),
        },
    }
    if table not in contracts:
        return (('text', 'blob', 'integer', 'real', 'null'),) * len(selected_columns)
    try:
        return tuple(contracts[table][column] for column in selected_columns)
    except KeyError as exc:
        raise ValueError('workflow_coding_specialized_column_unknown') from exc


def _validate_coding_data(conn: sqlite3.Connection, *, layout: str,
                          expected_org_slug: str | None,
                          budget: _Budget | None = None) -> _CodingInventory | None:
    """Positive setup/import/mapping/queued closure; refuse unsupported coding families.

    No ID skip-list or trusted flag: each supported native row is compared in
    full, with native storage types, against the complete independently parsed
    history/admission/journal/pointer closure. Other non-audit cells retain the shared
    unknown/malformed/duplicate/incomplete discriminator. Recovery must match
    the full schema first, before either legacy return. No task/schema effects.
    """
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    storage = None
    release = None
    imported = None
    mappings = None
    mapping_rows = {}
    queued = None
    coding_present = has_coding_schema_objects(conn)
    from runtime.infrastructure.workflow_schema import _sequential_validated_rows
    sequential = _sequential_validated_rows(conn)
    enclosing_budget = budget
    if coding_present:
        from runtime.infrastructure.workflow_schema import _read_structure
        _read_structure(conn)
        _validate_coding_dependencies(conn)
    if coding_present and expected_org_slug is not None:
        from runtime.workflows.coding_authority_history import (
            _Budget, _SetupHistoryReader, _bounded_rows, _read_setup_storage,
        )
        if budget is not None and type(budget) is not _Budget:
            raise ValueError('workflow_coding_data_invalid_budget')
        budget = _Budget() if budget is None else budget
        setups = _SetupHistoryReader(conn, expected_org_slug, budget)
        storage = _read_setup_storage(conn, expected_org_slug=expected_org_slug, reader=setups)
        from runtime.workflows._coding_registered_release import read_registered_release
        release = read_registered_release(conn, expected_org_slug=expected_org_slug, budget=budget)
        imported = None if release is None else release.human_import
        from runtime.workflows.coding_mapping_history import _read_mapping_storage
        from runtime.workflows._coding_mapping_admission import _MappingCaptures
        from runtime.workflows._coding_source_admission import source_storage
        captures = _MappingCaptures(conn, expected_org_slug, budget)
        mappings, mapping_rows = _read_mapping_storage(conn, expected_org_slug=expected_org_slug,
                                                       budget=budget, setups=setups, captures=captures)
        _, source_rows = source_storage(conn, expected_org_slug, budget, setups, captures, mappings)
        for table, entries in source_rows.items():
            index = mapping_rows.setdefault(table, {})
            for key, value in entries.items():
                budget.step()
                if key in index and index[key] != value:
                    raise ValueError('workflow_coding_source_row_conflict')
                index[key] = value
        if mappings is not None and release is None:
            raise ValueError('workflow_coding_mapping_release_missing')
        from runtime.workflows.coding_start_history import read_queued
        queued = read_queued(conn, expected_org_slug, budget, mappings, release, sequential=sequential)
    else:
        # A canonical settings pointer is a coding-family fact even without J
        # mappings/audits. Earlier layouts cannot silently treat it as absent.
        if 'org_settings' in tables and conn.execute(
                "SELECT 1 FROM org_settings WHERE section='coding' LIMIT 1").fetchone() is not None:
            raise ValueError('workflow_coding_settings_requires_complete_reader')
        budget = None  # Preserve the preceding layouts' standalone discriminator.
    if release is not None:
        from runtime.workflows.coding_authority_history import _bounded_rows
        for table in ('workflow_activations', 'workflow_binding_snapshots'):
            columns = tuple(row[1] for row in conn.execute(f'PRAGMA table_xinfo("{table}")'))
            where, args = 'template_version_id=?', (release.version_id,)
            if table == 'workflow_activations':
                where += ' OR template_identity_id=?'
                args += (release.identity_id,)
            for row in _bounded_rows(conn, table, columns,
                    (('text', 'blob', 'integer', 'real', 'null'),) * len(columns), budget,
                    where=where, args=args):
                data = dict(zip(columns, row[:len(columns)], strict=True))
                # Reserve encode_row/base64/canonical intermediates before
                # comparing the complete downstream row with queued history.
                from runtime.workflows._coding_release_history import _copies, _steps
                _steps(budget, 4 * len(columns))
                _copies(budget, 12 * sum(len(value) for value in data.values()
                                        if type(value) in (str, bytes)))
                if queued is None or not queued.matches(table, data):
                    raise ValueError('workflow_coding_downstream_row_mismatch')
    # Empty J is still a complete coding read: absence must not replenish or
    # bypass the allowance for the subsequent native typed-row discrimination.
    bounded_coding = budget is not None
    from runtime.infrastructure.workflow_sequential_schema import SEQUENTIAL_V2_TABLES
    for table in CODING_TABLES:
        if table not in tables:
            if coding_present:
                raise ValueError(f'workflow_coding_data_unsupported: missing {table}')
            continue
        if queued is not None and table != 'workflow_coding_mappings':
            continue  # All queued J rows reconstructed independently above.
        if table == 'workflow_coding_mappings' and mappings is not None:
            continue  # Every row is compared below against its complete closed prefix.
        if conn.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone() is not None:
            raise ValueError(f'workflow_coding_data_unsupported: {table}; complete family reader required')
    for table in sorted(tables):
        if not (table.startswith('workflow_') or table in ('tasks', 'task_results')):
            continue
        quoted = str(table).replace('"', '""')
        columns = [row[1] for row in conn.execute(f'PRAGMA table_xinfo("{quoted}")')]
        scalar = [column for column in columns if column in CODING_PREFIXES
                  or column in CODING_VALUES or column in CODING_NAMESPACE_COLUMNS]
        structured = [column for column in columns
                      if (column.endswith(('_bytes', '_json')) or column in ('payload', 'author_principal', 'published_by'))
                      and column not in ('submission_bytes', 'candidate_bytes')]
        selected_columns = scalar + structured
        native_setup = table in ('workflow_authorization_revisions', 'workflow_active_authorizations')
        native_import = table in ('workflow_template_identities', 'workflow_template_drafts',
            'workflow_template_versions', 'workflow_template_identity_versions',
            'workflow_template_publish_operations', 'workflow_admission_records')
        native_mapping = mappings is not None and table in (
            'workflow_coding_mappings', 'workflow_admission_records', 'workflow_authorization_revisions')
        native_queued = queued is not None and table in (
            *queued.admitted.keys(), *CODING_TABLES)
        native_sequential = table in SEQUENTIAL_V2_TABLES and table in sequential
        sequential_rows = {}
        if native_sequential:
            # The complete sequential reader has authenticated these full rows
            # before entering the retained readers in the same snapshot. Exact
            # family names come from the DDL owner, never a namespace prefix.
            sequential_keys = tuple(row[1] for row in sorted(conn.execute(f'PRAGMA table_xinfo("{quoted}")'),
                key=lambda row: row[5]) if row[5])
            for expected in sequential[table]:
                if bounded_coding:
                    budget.step()
                sequential_rows[tuple((type(expected[key]), expected[key]) for key in sequential_keys)] = expected
        # Enrollment chooses the full comparison projection, never a table-wide
        # coding charge. Ordinary rows remain ordinary after mapping/start.
        table_bounded = bounded_coding
        if native_setup or native_import or native_mapping or native_queued or native_sequential:
            selected_columns = columns
        if not selected_columns:
            continue
        # Refusal tracebacks may outlive the connection; close every owned
        # scan (including nested candidate acquisition) before leaving this read.
        with ExitStack() as scans:
            if table_bounded:
                allowed = _coding_column_masks(table, selected_columns)
                if table in CODING_TABLES:
                    bounded = _bounded_rows(conn, table, tuple(selected_columns), allowed, budget, with_rowid=True,
                                            value_limit=16777216 if table == 'workflow_coding_events' else 1048576)
                    scans.enter_context(closing(bounded))
                    rows = ((row[0], False, *row[1:len(selected_columns) + 1]) for row in bounded)
                else:
                    keys = tuple(row[1] for row in sorted(conn.execute(f'PRAGMA table_xinfo("{quoted}")'),
                                                           key=lambda row: row[5]) if row[5]) or ('rowid',)
                    def locator(expected):
                        return tuple((type(expected[key]), expected[key]) for key in keys)
                    known = set()
                    for expected in sequential_rows.values():
                        budget.step()
                        known.add(locator(expected))
                    for expected in mapping_rows.get(table, {}).values():
                        budget.step()
                        known.add(locator(expected))
                    if release is not None:
                        for name, expected in release.rows:
                            budget.step()
                            if name == table:
                                known.add(locator(expected))
                    if native_setup and storage is not None:
                        entries = (storage.issuances if table == 'workflow_authorization_revisions' else storage.pointers)
                        for entry in entries:
                            budget.step()
                            identity = entry.authorization_id if table == 'workflow_authorization_revisions' else entry[0]
                            known.add(((str, identity),))
                    if native_queued:
                        from runtime.workflows.coding_authority_history import _decoded
                        for raw in queued.admitted.get(table, ()):
                            # The independently reconstructed encoding locates a key
                            # only. Charge this copy/decode; full typed equality below
                            # remains mandatory even if the key is unchanged.
                            budget.consumed += len(raw)
                            if budget.remaining_bytes < 0:
                                from runtime.workflows._read_exhaustion import refuse
                                refuse(ValueError('workflow_coding_candidate_copy_bound'), budget, 'bytes', len(raw), budget.remaining_bytes + len(raw))
                            expected = _decoded(json.loads(raw), budget)
                            known.add(locator(expected))
                    rows = scans.enter_context(closing(_coding_candidate_rows(conn, table, selected_columns, allowed, budget,
                        scalar=scalar, structured=structured, keys=keys, known=known)))
            else:
                scan = scans.enter_context(closing(_coding_scan_rows(
                    conn, table, selected_columns, where='', args=(), ordered=False)))
                rows = ((row[0], False, *row[1:]) for row in scan)
            for rowid, expected_candidate, *row in rows:
                if table_bounded and row == [None]:
                    continue  # Already discriminated ordinary metadata, no coding spend.
                data = dict(zip(selected_columns, row, strict=True))
                if native_sequential:
                    expected = sequential_rows.get(tuple((type(data.get(key)), data.get(key)) for key in sequential_keys))
                    if (expected is None or data.keys() != expected.keys()
                            or any(type(data[key]) is not type(value) or data[key] != value
                                   for key, value in expected.items())):
                        raise ValueError('workflow_seq_legacy_row_mismatch')
                    if table_bounded:
                        for _ in data:
                            budget.step()
                    continue  # Complete typed row comparison, not discriminator masking.
                if native_queued and queued.matches(table, data):
                    budget.step()
                    continue  # Complete typed row equality after independent semantic closure.
                if table in CODING_TABLES and table != 'workflow_coding_mappings':
                    raise ValueError('workflow_coding_queued_row_mismatch')
                if native_mapping:
                    budget.step()
                    expected = mapping_rows.get(table, {}).get((type(data.get('id')), data.get('id')))
                    if expected is not None:
                        budget.step()  # index lookup is never positive admission
                        equal = data.keys() == expected.keys()
                        for key, value in expected.items():
                            budget.step()
                            equal = equal and type(data.get(key)) is type(value) and data[key] == value
                        if equal:
                            continue  # Complete typed row equality, not an ID exemption.
                    if table == 'workflow_coding_mappings':
                        raise ValueError('workflow_coding_mapping_row_mismatch')
                if release is not None and native_import:
                    if table_bounded:
                        # Complete four/six-row release comparison is also charged here.
                        for _, expected in release.rows:
                            for _ in expected:
                                budget.step()
                    if release.matches(table, data):
                        continue  # Complete independently derived typed row, never an ID exemption.
                if native_setup and storage is not None:
                    # A supported family dispatch is an exact whole-row equality,
                    # never an exemption based solely on namespace, ID or digest.
                    if table == 'workflow_authorization_revisions':
                        for entry in storage.issuances:
                            if table_bounded:
                                budget.step()
                            expected = dict(id=entry.authorization_id, namespace=entry.namespace,
                                revision=entry.revision, authority_bytes=entry.authority_bytes,
                                authority_digest=entry.authority_digest,
                                source_pin='coding-capability-issuer@1', created_at=entry.created_at)
                            if (data.keys() == expected.keys() and all(type(data[key]) is type(value)
                                    and data[key] == value for key, value in expected.items())):
                                break
                        else:
                            entry = None
                        if entry is not None:
                            continue
                    elif (type(data.get('namespace')) is str
                            and type(data.get('authorization_revision_id')) is str
                            and set(data) == {'namespace', 'authorization_revision_id'}
                            and (data['namespace'], data['authorization_revision_id']) in storage.pointers):
                        continue
                if expected_candidate:
                    raise ValueError('workflow_coding_expected_row_mismatch')
                for column, raw in zip(selected_columns, row, strict=True):
                    if table_bounded:
                        budget.step()  # scalar classification or one metadata decode
                    if column in scalar:
                        if _coding_scalar(column, raw):
                            raise ValueError(f'workflow_coding_data_unsupported: {table}.{column}; coding reader required')
                    else:
                        native_decision = table == 'task_results' and column == 'decision_json'
                        _refuse_coding_metadata(raw, location=f'{table}.{column}',
                            budget=budget if table_bounded else None,
                            recognition_budget=enclosing_budget if native_decision else None,
                            sequential=sequential if native_decision else None,
                            result_id=rowid if native_decision else None)
    if queued is not None:
        return _CodingInventory(budget, release, imported, mappings, queued)
    return None
