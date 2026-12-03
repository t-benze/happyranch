"""Operational metrics endpoint (THR-066).

GET /api/v1/metrics — bearer-authed JSON snapshot of daemon runtime health.
Pull-gauges (tasks, jobs, sessions, queue depth) are computed at request
time from live state, never stored in the registry.

GET /api/v1/metrics/history — bounded UTC series by default, explicit raw compatibility.
GET /api/v1/metrics/receipts — 50-item evidence pages.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from runtime.daemon.auth import require_token
from runtime.daemon.metrics_store import compose_metrics_snapshot
from runtime.daemon.state import DaemonState
from runtime.daemon.health_evidence import receipt_page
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
    # Compatibility view only: never rewrite stored legacy JSON or columns.
    for row in rows:
        try:
            snapshot = json.loads(row['snapshot_json'])
        except (ValueError, TypeError):
            continue
        if not isinstance(snapshot, dict):
            continue
        snapshot.pop('launch_attempts', None)
        sources = snapshot.get('sources')
        if isinstance(sources, dict):
            sources.pop('launch_attempts', None)
        row['snapshot_json'] = json.dumps(snapshot, separators=(',', ':'))
    return {"snapshots": rows}


@router.get('/metrics/receipts', responses={409: {'description': 'Receipt cursor expired'}})
def metrics_receipts(request: Request, cursor: str | None = None) -> dict:
    state: DaemonState = request.app.state.daemon
    if state.host_session_store is None:
        return {'items': [], 'more_results_available': None,
                'next_cursor': None, 'source_available': False, 'observed_at': None}
    return {**receipt_page(state.host_session_store.snapshot(), cursor), 'source_available': True}
