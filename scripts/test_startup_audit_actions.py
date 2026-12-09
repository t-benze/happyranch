"""Retained startup audit validation on indexed, duplicate-heavy native history."""
from __future__ import annotations

import sqlite3

import pytest

from runtime.infrastructure.workflow_coding_schema import _read_retained_coding, _refuse_coding_metadata
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget


def test_repeated_audit_actions_fit_original_sql_allowance() -> None:
    with sqlite3.connect(':memory:') as conn:
        conn.executescript('CREATE TABLE audit_log (id INTEGER PRIMARY KEY, action TEXT NOT NULL, payload TEXT);'
                           'CREATE INDEX idx_audit_log_action ON audit_log(action);')
        conn.executemany('INSERT INTO audit_log(action,payload) VALUES (?,?)',
                         (('session_start', '{}') for _ in range(500_000)))
        conn.execute("INSERT INTO audit_log(action,payload) VALUES ('completion_report','{}')")
        conn.commit()
        conn.execute('BEGIN')
        before = conn.total_changes
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            assert _read_retained_coding(conn, expected_org_slug='synthetic') is None
        assert conn.in_transaction and conn.total_changes == before
        assert conn.execute('SELECT count(*) FROM audit_log').fetchone() == (500_001,)
        conn.rollback()


@pytest.mark.parametrize('raw', [
    '{"outer":[{"format":"workflow-coding@1"}]}',
    '{"fo\\u0072mat":"workflow-coding@1"}',
    '{"format":"workflow-coding@1","format":"ordinary"}',
    '{"outer":[{"format":"workflow-coding@1"}',
    '{"format":"workflow-coding@1"}'.encode('utf16'),
])
def test_ordinary_discriminator_keeps_reserved_members(raw: str | bytes) -> None:
    with pytest.raises(ValueError, match='workflow_coding_data_unsupported: audit_log.payload'):
        _refuse_coding_metadata(raw, location='audit_log.payload', budget=None)


def test_ordinary_discriminator_allows_prose_mentions() -> None:
    _refuse_coding_metadata('{"summary":"workflow-coding@1","outer":{"value":"coding"}}',
                           location='audit_log.payload', budget=None)


@pytest.mark.parametrize(('action', 'payload', 'reason'), [
    ('CoDiNg_unrecognized', '{}', 'workflow_coding_data_unsupported: audit_log.action'),
    ('completion_report', '{"format":"workflow-coding@1"}', 'workflow_coding_data_unsupported'),
    ('org_config_write', '{"format":"workflow-coding@1"}', 'workflow_coding_data_unsupported'),
])
def test_selected_audits_keep_original_refusals(action: str, payload: str, reason: str) -> None:
    with sqlite3.connect(':memory:') as conn:
        conn.executescript('CREATE TABLE audit_log (id INTEGER PRIMARY KEY, action TEXT NOT NULL, payload TEXT);'
                           'CREATE INDEX idx_audit_log_action ON audit_log(action);')
        conn.execute('INSERT INTO audit_log(action,payload) VALUES (?,?)', (action, payload))
        conn.commit()
        conn.execute('BEGIN')
        before = conn.total_changes
        with pytest.raises(ValueError, match=reason):
            with _sql_budget(conn, _ReadBudget()):
                _read_retained_coding(conn, expected_org_slug='synthetic')
        assert conn.in_transaction and conn.total_changes == before
        assert conn.execute('SELECT action,payload FROM audit_log').fetchall() == [(action, payload)]
        conn.rollback()
