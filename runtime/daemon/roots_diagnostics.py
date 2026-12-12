"""Closed diagnostics for the two roots reads, including dependency refusals."""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import sqlite3
from uuid import uuid4

from fastapi import Request

_ROUTES = {'/api/v1/orgs/{slug}/tasks/roots', '/api/v1/orgs/{slug}/tasks/roots/export'}
_CODES = frozenset({
    'no_active_runtime', 'attachment_retiring', 'attachment_changed_during_read', 'unknown_org',
    'too_many_attachments', 'attachment_too_large', 'unknown_task', 'pause_control_unavailable', 'task_thread_origin_unavailable',
    'census_database_busy', 'census_database_deadline', 'census_database_scan_limit',
    'census_database_size_limit', 'census_read_deadline', 'census_read_size_limit',
    'census_read_filter', 'census_closure_limit', 'census_request_limit', 'census_reference_limit',
    'attribute_storage_unavailable', 'attribute_filter_invalid', 'attribute_filter_unknown_key',
    'attribute_filter_not_numeric', 'attribute_filter_inverted_range', 'invalid_request',
    'task_export_invalid', 'task_export_too_large', 'team_move_task_owner_unavailable',
    'team_move_task_team_unavailable', 'team_move_task_identity_unavailable',
    'team_move_preparation_missing', 'team_move_preparation_unsettled', 'team_move_native_held',
})
_CLASSES = frozenset({
    'SecretError', 'MultiPartException', 'HTTPException', 'RequestValidationError', 'ValidationError', 'JSONDecodeError', 'UnicodeError',
    '_OrgBusyError', 'TeamMoveError', 'DeferredTeamMove', 'PauseControlError',
    'CensusReadUnavailable', 'TaskThreadOriginUnavailable', 'AttributeFilterError',
    'AttributeStoreError', 'AttributeConflictError', 'Error', 'DatabaseError', 'DataError',
    'IntegrityError', 'InterfaceError', 'InternalError', 'NotSupportedError', 'OperationalError',
    'ProgrammingError',
})


def log_roots_refusal(request: Request, status: int, detail: object, exc: BaseException) -> None:
    route = getattr(request.scope.get('route'), 'path', None)
    if route not in _ROUTES:
        return
    code = detail.get('code') if type(detail) is dict else detail
    name = type(exc).__name__
    if type(code) is not str or code not in _CODES:
        code = 'team_move_conflict' if name in ('TeamMoveError', 'DeferredTeamMove') else 'roots_refused'
    # Follow explicit translations only. Never format an exception, URL or detail.
    sql_code = None
    cause = exc
    for _ in range(4):
        if isinstance(cause, sqlite3.Error):
            name = type(cause).__name__
            sql_code = getattr(cause, 'sqlite_errorcode', None)
            break
        cause = cause.__cause__
        if cause is None:
            break
    logging.getLogger('happyranch.tasks.roots').warning(
        '%s roots_refusal route=%s status=%d code=%s exception=%s sqlite_code=%s correlation_id=%s',
        datetime.now(timezone.utc).isoformat(), route, status, code,
        name if name in _CLASSES else 'Exception', sql_code if type(sql_code) is int else '-', uuid4().hex,
    )
