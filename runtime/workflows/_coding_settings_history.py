"""Independent bounded human publication closure, within caller-owned reads."""
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass

from runtime.workflows._read_exhaustion import check as _budget_check

from runtime.workflows._coding_settings_records import HUMAN_RECORD, SettingsSnapshot, account, captured_configuration
from runtime.workflows.coding_authority_history import _bounded_rows
from runtime.workflows.coding_saved_records import VALUE_LIMIT, _canonical, _check, _hash, _json, _model

AUDIT_COLUMNS = ('id', 'task_id', 'agent', 'action', 'payload', 'timestamp')
AUDIT_TYPES = ('integer', 'text', 'text', 'text', 'text', 'text')


@dataclass(frozen=True)
class HumanPublication:
    payload: dict
    command_bytes: bytes
    audit_rows: tuple[dict, dict]


def _coding_config_candidate(task_id, raw):
    """Top-level coding section/scope, including duplicate and truncated members.

    Other sections may legitimately contain arbitrary nested section values.
    This lexer only selects; the original closed publication reader validates.
    """
    if task_id == 'config:coding':
        return True
    if not isinstance(raw, (str, bytes)):
        return False
    from runtime.infrastructure.workflow_coding_schema import _metadata_string
    text = raw.decode(json.detect_encoding(raw), errors='replace') if isinstance(raw, bytes) else raw
    index, depth = 0, 0
    while index < len(text):
        char = text[index]
        if char == '"':
            key, index, complete = _metadata_string(text, index, None)
            if depth != 1 or not complete or key != 'section':
                continue
            following = index
            while following < len(text) and text[following] in ' \t\r\n':
                following += 1
            if following == len(text) or text[following] != ':':
                continue
            following += 1
            while following < len(text) and text[following] in ' \t\r\n':
                following += 1
            if following < len(text) and text[following] == '"':
                value, index, complete = _metadata_string(text, following, None)
                if value == 'coding' or (not complete and 'coding'.startswith(value)):
                    return True
            continue
        if char in '{[':
            depth += 1
        elif char in '}]':
            depth -= 1
        index += 1
    return False


def _audit_rows(conn, budget, *, where, args=(), configs=False):
    if configs:
        candidates = (rowid for rowid, task_id, raw in conn.execute(
            'SELECT rowid,task_id,payload FROM audit_log WHERE ' + where, args)
            if _coding_config_candidate(task_id, raw))
        selections = (('rowid=?', (rowid,)) for rowid in candidates)
    else:
        selections = ((where, args),)
    count = 0
    for selected, parameters in selections:
        for row in _bounded_rows(conn, 'audit_log', AUDIT_COLUMNS,
                tuple((kind,) for kind in AUDIT_TYPES), budget,
                where=selected, args=parameters, maximum=1024 - count):
            count += 1
            values = budget.row(row, AUDIT_TYPES, counted=True, charged=True)
            _check(type(values[0]) is int and values[0] > 0)
            yield dict(zip(AUDIT_COLUMNS, values, strict=True))


def snapshot_for(values: tuple, record: dict, command: dict, previous: dict | None) -> dict:
    snapshot = dict(format='workflow-coding-settings-snapshot@1', org_slug=values[1],
        generation=command['expected_generation'] + 1, admission=command['admission'],
        release=command['mapping']['release'],
        mapping=dict(id=values[0], generation=values[3], digest=values[8]),
        operation_key=command['operation_key'], request_digest=values[6],
        previous_snapshot_digest=None if previous is None else _hash(_canonical(previous)),
        published_at=values[9], published_by='human:founder')
    _model(SettingsSnapshot, snapshot)
    _check(record['settings'] == dict(generation=snapshot['generation'],
        admission=snapshot['admission'], previous_snapshot_digest=snapshot['previous_snapshot_digest']))
    return snapshot


def human_mapping(values, record, command, previous_mapping, previous_snapshot,
                  selected: HumanPublication, budget) -> dict:
    """Original captured authority versus complete preceding mapping equality."""
    _check(record['format'] == HUMAN_RECORD and selected.command_bytes == _canonical(command)
           and re.fullmatch(r'coding-mapping:[0-9a-f]{32}', values[0]) is not None
           and re.fullmatch(r'coding-settings-admission:[0-9a-f]{32}',
                            record['authority']['admission_record_id']) is not None)
    captured_configuration(record, command, previous_mapping, budget)
    snapshot = account(snapshot_for(values, record, command, previous_snapshot), budget)
    expected = dict(format='workflow-coding-settings-publication@1', org_slug=values[1],
        principal='human:founder', operation_key=values[5], request_digest=values[6],
        command_bytes_base64=record['command_bytes_base64'], mapping_id=values[0],
        mapping_generation=values[3], mapping_digest=values[8],
        admission_id=record['authority']['admission_record_id'], before=previous_snapshot, after=snapshot)
    _check(_canonical(selected.payload) == _canonical(expected))
    _check(snapshot['generation'] == (1 if previous_snapshot is None else previous_snapshot['generation'] + 1))
    return snapshot


def current_snapshot(conn, org, budget, history, captures) -> dict | None:
    """Validate the one current pointer even when no mapping row exists."""
    captures.load()
    expected = None
    if history is not None:
        for entry in history.mappings:
            if type(entry.source_capture) is HumanPublication:
                expected = entry.source_capture.payload['after']
    rows = list(_bounded_rows(conn, 'org_settings',
        ('section', 'value_json', 'updated_at', 'updated_by'),
        (('text',), ('text',), ('text',), ('text',)), budget,
        where="section='coding'", maximum=1))
    _check(len(rows) == (0 if expected is None else 1))
    if rows:
        section, raw, at, by = budget.row(rows[0], ('text',) * 4, counted=True, charged=True)
        actual = account(_json(raw.encode('utf8'), VALUE_LIMIT), budget)
        _model(SettingsSnapshot, actual)
        _check(section == 'coding' and _canonical(actual) == _canonical(expected) and expected['org_slug'] == org
               and at == expected['published_at'] and by == 'founder')
    if history is None:
        _check(not captures.by_mapping)
    return expected
