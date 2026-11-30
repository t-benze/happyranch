"""Operational metrics endpoint (THR-066).

GET /api/v1/metrics — bearer-authed JSON snapshot of daemon runtime health.
Pull-gauges (tasks, jobs, sessions, queue depth) are computed at request
time from live state, never stored in the registry.

GET /api/v1/metrics/history — bounded UTC series by default, explicit raw compatibility.
GET /api/v1/metrics/{launch-attempts,receipts} — 50-item evidence pages.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from runtime.daemon.auth import require_token
from runtime.daemon.metrics_store import compose_metrics_snapshot
from runtime.daemon.state import DaemonState
from runtime.daemon.health_evidence import decode_cursor, encode_cursor, receipt_page
from runtime.daemon.launch_attempts import read_launch_attempts
from runtime.daemon import metrics_history as history_projection

_MAX_LIMIT = 5000
_DEFAULT_LIMIT = 500

router = APIRouter(dependencies=[require_token()])


@router.get("/metrics")
def metrics(request: Request) -> dict:
    state: DaemonState = request.app.state.daemon
    return compose_metrics_snapshot(state)


@router.get("/metrics/history", responses={503: {'description': 'History store unavailable'}})
def metrics_history(
    request: Request,
    since: str | None = Query(None, description="ISO-8601 lower bound (inclusive)"),
    until: str | None = Query(None, description="ISO upper bound: bucketed exclusive, raw inclusive"),
    limit: int = Query(_DEFAULT_LIMIT, ge=1, le=_MAX_LIMIT, description="Raw mode only: max rows"),
    mode: Literal['bucketed', 'raw'] = 'bucketed',
    buckets: int = Query(400, ge=1, le=400),
) -> dict:
    state: DaemonState = request.app.state.daemon
    if mode == 'bucketed':
        end = until or datetime.now(timezone.utc).isoformat()
        try:
            start = since or (history_projection.utc(end) - timedelta(hours=24)).isoformat()
            if state.metrics_store is None:
                raise HTTPException(503, 'metrics history store unavailable')
            return state.metrics_store.history(start, end, buckets)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    if state.metrics_store is None:
        return {"snapshots": []}
    rows = state.metrics_store.query(since=since, until=until, limit=limit)
    return {"snapshots": rows}


@router.get('/metrics/launch-attempts', responses={404: {'description': 'Organization not loaded'},
                                                409: {'description': 'Launch cursor expired'}})
def metrics_launch_attempts(
    request: Request, org: str,
    kind: Literal['recent_attempts', 'unresolved', 'failed_before_start',
                  'post_start_failure_evidence'] = 'recent_attempts',
    cursor: str | None = None, since: str | None = None,
) -> dict:
    state: DaemonState = request.app.state.daemon
    pinned = decode_cursor(cursor) if cursor else {}
    if since is not None:
        try:
            since = history_projection.utc(since).isoformat()
        except ValueError:
            raise HTTPException(422, 'since must be an aware ISO timestamp') from None
    if pinned and (pinned.get('org') != org or pinned.get('kind') != kind or pinned.get('since') != since):
        raise HTTPException(422, 'cursor does not match org, kind and since')
    if pinned and (type(pinned.get('cutoff')) is not int or type(pinned.get('before')) is not int):
        raise HTTPException(422, 'invalid launch cursor')
    if pinned and (not isinstance(pinned.get('source_window'), list) or
                   len(pinned['source_window']) != 2 or
                   any(type(value) is not int for value in pinned['source_window'])):
        raise HTTPException(422, 'invalid launch source window')
    with state.capture_orgs() as orgs:
        current = orgs.get(org)
        if current is None:
            raise HTTPException(404, 'organization is not loaded')
        result = read_launch_attempts(current.db.db_path, org, since=since, views=(kind,),
            cutoff_id=pinned.get('cutoff'), cursors={kind: pinned['before']} if pinned else None)
    source_window = result.pop('source_window', None)
    if pinned and result['source_available'] and pinned['source_window'] != source_window:
        raise HTTPException(409, 'launch cursor expired; restart the retained window')
    page = result.pop(kind)
    if result['source_available'] and page['more_results_available']:
        page['next_cursor'] = encode_cursor({'org': org, 'kind': kind, 'since': since,
            'cutoff': result['cutoff_id'], 'before': page['next_before_id'],
            'source_window': source_window})
    else:
        page['next_cursor'] = None
    page.pop('next_before_id')
    return {**result, **page, 'org': org, 'kind': kind}


@router.get('/metrics/receipts', responses={409: {'description': 'Receipt cursor expired'}})
def metrics_receipts(request: Request, cursor: str | None = None) -> dict:
    state: DaemonState = request.app.state.daemon
    if state.host_session_store is None:
        return {'items': [], 'more_results_available': None,
                'next_cursor': None, 'source_available': False, 'observed_at': None}
    return {**receipt_page(state.host_session_store.snapshot(), cursor), 'source_available': True}
