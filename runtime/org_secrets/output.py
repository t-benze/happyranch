"""Saved diagnostic projections; canonical identities/proofs never enter here."""
from __future__ import annotations

from contextvars import ContextVar
import copy
import io
import json
import logging
from pathlib import Path
import threading
from collections.abc import Callable
from starlette.types import ASGIApp, Scope, Receive, Send

from runtime.org_secrets.matching import MARKER, Snapshot, StreamingMasker, replace_spans, text_leaves, utf8_chunks
from runtime.org_secrets.names import SecretError

_PUBLISHED: dict[Path, Snapshot] = {}
_PUBLICATION_LOCK = threading.Lock()
_SCOPE: ContextVar[dict | None] = ContextVar('secret_access_scope', default=None)
_CLOSED = 'org_secret_diagnostic_unavailable'
_ORG_ROOTS: Callable[[], tuple[Path, ...]] | None = None


def set_logging_orgs(roots: Callable[[], tuple[Path, ...]]) -> None:
    global _ORG_ROOTS
    _ORG_ROOTS = roots


def publish_snapshot(root: Path, snapshot: Snapshot) -> None:
    """Copy-on-write current sets only, published outside all log formatting."""
    global _PUBLISHED
    with _PUBLICATION_LOCK:
        _PUBLISHED = {**_PUBLISHED, root: snapshot}


def current_snapshot(root: Path) -> Snapshot:
    from runtime.org_secrets.store import store_for

    try:
        return store_for(root).content_snapshot()
    except SecretError:
        snapshot = Snapshot(0, 'store_unavailable', ())
        publish_snapshot(root.resolve(), snapshot)
        return snapshot


def mask(text: str, snapshot: Snapshot) -> str:
    if snapshot.availability == 'store_unavailable':
        return _CLOSED
    return replace_spans(text, snapshot)


def mask_text(root: Path, text: str) -> str:
    return mask(text, current_snapshot(root))


def published_snapshot(root: Path) -> Snapshot:
    return _PUBLISHED.get(root.resolve(), Snapshot(0, 'store_unavailable', ()))


def db_snapshot(db: object) -> Snapshot:
    """Only org-owned diagnostic callers; no generic database interception."""
    path = getattr(db, 'db_path', None)
    # These owners may hold the DB writer. Publication is immutable and does
    # not acquire a store/keyring lock or reverse the native lock order.
    return published_snapshot(path.parent) if path is not None else Snapshot(0, 'store_unavailable', ())


def mask_db_text(db: object, text: str | None) -> str | None:
    return mask(text, db_snapshot(db)) if text is not None else None


def mask_usage(raw: str | None, snapshot: Snapshot) -> str | None:
    """JSON text leaves only; counters/classification always use original input."""
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return mask(raw, snapshot)
    holder = [value]
    pending = [(holder, 0)]
    while pending:
        parent, key = pending.pop()
        item = parent[key]
        if isinstance(item, str):
            parent[key] = mask(item, snapshot)
        elif isinstance(item, list):
            pending.extend((item, index) for index in range(len(item)))
        elif isinstance(item, dict):
            # Usage keys are producer text too; never mutate numeric values.
            pairs = [(mask(name, snapshot), child) for name, child in item.items()]
            # A diagnostic key collision must not silently drop a counter.
            if len({name for name, _ in pairs}) != len(pairs):
                return json.dumps(_CLOSED)
            item.clear()
            item.update(pairs)
            pending.extend((item, name) for name in item)
    return json.dumps(holder[0], ensure_ascii=False)


def logging_snapshot() -> Snapshot | None:
    """No key/store I/O, mutable-record sharing or historical value registry."""
    published = _PUBLISHED
    roots = _ORG_ROOTS() if _ORG_ROOTS is not None else tuple(published)
    snapshots = [published.get(root) for root in roots]
    if not snapshots:
        return Snapshot(0, 'available', ()) if _ORG_ROOTS is not None else None
    if any(item is None or item.availability != 'available' for item in snapshots):
        return None
    return Snapshot(0, 'available', tuple(dict.fromkeys(
        value for item in snapshots for value in item.values)))


class SecretAccessScope:
    """Retain the ASGI route object until Uvicorn emits response-start access."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        token = _SCOPE.set(scope if scope['type'] == 'http' else None)
        try:
            await self.app(scope, receive, send)
        finally:
            _SCOPE.reset(token)


def _log_arg(value: object, snapshot: Snapshot, seen: set[int]) -> object:
    """Sanitize before %r/container repr can escape a multiline value."""
    if isinstance(value, str):
        return mask(value, snapshot)
    if isinstance(value, bytes):
        masker = StreamingMasker(snapshot)
        return b''.join((*masker.feed(value), *masker.feed(b'', eof=True)))
    if value is None or type(value) in (bool, int, float):
        return value
    if isinstance(value, (tuple, list, dict)) and id(value) not in seen and len(seen) < 1024:
        seen.add(id(value))
        if isinstance(value, dict):
            return {_log_arg(key, snapshot, seen): _log_arg(item, snapshot, seen) for key, item in value.items()}
        children = [_log_arg(item, snapshot, seen) for item in value]
        return tuple(children) if isinstance(value, tuple) else children
    return _CLOSED


def _close_exception(record: logging.LogRecord, snapshot: Snapshot) -> bool:
    """Close sensitive exception graphs at output without mutating native args."""
    if not record.exc_info:
        return False
    pending, seen = [record.exc_info[1]], set()
    while pending:
        error = pending.pop()
        if error is None or id(error) in seen:
            continue
        seen.add(id(error))
        notes = getattr(error, '__notes__', ())
        if (any(type(arg) not in (str, bytes, int, float, bool, type(None)) for arg in error.args)
                or not isinstance(notes, (list, tuple)) or any(not isinstance(note, str) for note in notes)):
            return True
        fields = (str(error), error.args, getattr(error, '__notes__', ()),
                  getattr(error, 'filename', None), getattr(error, 'filename2', None))
        for item in text_leaves(fields):
            if snapshot.contains(utf8_chunks(item) if isinstance(item, str) else (item,)):
                return True
        # Unknown argument objects may expose values through their repr; close
        # that diagnostic rather than invoke them from traceback formatting.
        tb = error.__traceback__
        while tb is not None:
            if snapshot.contains(utf8_chunks(tb.tb_frame.f_code.co_filename)):
                return True
            tb = tb.tb_next
        pending.extend((error.__cause__, error.__context__))
    return False


def install_closed_secret_logging() -> None:
    """Guard existing AND future standard Python/Uvicorn handlers.

    B calls this immediately after initial basicConfig, before any org/key
    initialization. Wrapping Handler.format also covers later dictConfig
    handlers, without modifying record/exception objects used by native owners.
    Native writes outside Python handlers require separate B qualification.
    """
    original = logging.Handler.format
    if getattr(original, '_org_secret_closed', False):
        return

    def closed_format(handler: logging.Handler, record: logging.LogRecord) -> str:
        try:
            snapshot = logging_snapshot()
            if snapshot is None:
                return _CLOSED
            safe = copy.copy(record)
            if record.name == 'uvicorn.access':
                scope = _SCOPE.get() or {}
                route = getattr(scope.get('route'), 'path', '<unmatched>')
                method = scope.get('method', '<unknown>')
                if method not in {'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'CONNECT', 'TRACE'}:
                    method = '<unknown>'
                status = record.args[-1] if isinstance(record.args, tuple) and record.args else None
                status = status if type(status) is int and 100 <= status <= 599 else '<unknown>'
                return mask(f'{method} {route} {status}', snapshot)
            safe.args = _log_arg(record.args, snapshot, set())
            if isinstance(record.msg, str):
                safe.msg = mask(record.msg, snapshot)
            else:
                safe.msg = _CLOSED
                safe.args = ()
            for key, value in record.__dict__.items():
                if key not in {'msg', 'args', 'exc_info'}:
                    setattr(safe, key, _log_arg(value, snapshot, set()))
            if _close_exception(record, snapshot):
                safe.exc_info = None
                safe.exc_text = 'org_secret_exception'
            # The fully formatted output includes args, cached exc_text,
            # filenames, cause/context, notes and custom formatter fields.
            # Markers emitted by pre-format projections stay atomic; never
            # search replacement bytes again after %r/formatter expansion.
            rendered = original(handler, safe)
            result = io.StringIO()
            offset = 0
            while (end := rendered.find(MARKER, offset)) >= 0:
                if end > offset:
                    result.write(mask(rendered[offset:end], snapshot))
                result.write(MARKER)
                offset = end + len(MARKER)
            if offset < len(rendered):
                result.write(mask(rendered[offset:], snapshot))
            return result.getvalue()
        except Exception:
            return _CLOSED

    closed_format._org_secret_closed = True
    logging.Handler.format = closed_format
