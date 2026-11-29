"""Saved diagnostic projections with explicit canonical-region preservation."""
from __future__ import annotations

from contextvars import ContextVar
import copy
import io
import json
import logging
from pathlib import Path
import threading
import uuid
from collections.abc import Callable
from starlette.types import ASGIApp, Scope, Receive, Send

from runtime.org_secrets.matching import MARKER, Snapshot, StreamingMasker, covered_spans, replace_spans, text_leaves, utf8_chunks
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


def mask_rendered(parts: list[tuple[str, bool]], snapshot: Snapshot) -> str:
    """Scan final rendering, replacing prose while preserving exact native parts.

    The flag identifies canonical fields at construction, never by searching
    their spelling in prose. Matches crossing a native boundary lose their
    prose portion; canonical IDs, timestamps and proof regions remain exact.
    """
    if snapshot.availability == 'store_unavailable':
        return ''.join(text if exact or not text else _CLOSED for text, exact in parts)
    encoded: list[tuple[bytes, bool]] = []
    for text, exact in parts:
        raw = text.encode('utf-8')
        if encoded and encoded[-1][1] == exact:
            encoded[-1] = (encoded[-1][0] + raw, exact)
        else:
            encoded.append((raw, exact))
    spans = iter(covered_spans(b''.join(raw for raw, _ in encoded), snapshot.values))
    span = next(spans, None)
    result = bytearray()
    offset = 0
    for raw, exact in encoded:
        end = offset + len(raw)
        cursor = offset
        while span is not None and span[0] < end:
            left, right = span
            if right > cursor and not exact:
                result.extend(raw[cursor - offset:max(cursor, left) - offset])
                result.extend(MARKER.encode())
                cursor = min(end, right)
            if right > end:
                break
            span = next(spans, None)
        result.extend(raw if exact else raw[cursor - offset:])
        offset = end
    return result.decode('utf-8')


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


def _log_arg(value: object, snapshot: Snapshot, seen: set[int], *, marker: str = MARKER) -> object:
    """Sanitize before %r/container repr can escape a multiline value."""
    if isinstance(value, str):
        if marker != MARKER and marker in value:
            raise ValueError('ambiguous_log_replacement')
        return replace_spans(value, snapshot, marker=marker)
    if isinstance(value, bytes):
        if marker != MARKER and marker.encode() in value:
            raise ValueError('ambiguous_log_replacement')
        masker = StreamingMasker(snapshot, marker=marker)
        return b''.join((*masker.feed(value), *masker.feed(b'', eof=True)))
    if value is None or type(value) in (bool, int, float):
        return value
    if isinstance(value, (tuple, list, dict)) and id(value) not in seen and len(seen) < 1024:
        seen.add(id(value))
        if isinstance(value, dict):
            return {_log_arg(key, snapshot, seen, marker=marker): _log_arg(item, snapshot, seen, marker=marker) for key, item in value.items()}
        children = [_log_arg(item, snapshot, seen, marker=marker) for item in value]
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

    Daemon main installs this immediately after initial basicConfig, before
    the first startup record or any org/key initialization, on native, frozen
    and service launches. Wrapping Handler.format also covers later Uvicorn
    dictConfig handlers, without modifying record/exception objects used by
    native owners. Native writes outside Python handlers are not intercepted.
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
            # Only actual replacements receive this per-format token. Literal
            # MARKER text stays source text and participates in the final scan.
            replacement = 'ORGSECRETMASK' + uuid.uuid4().hex + 'END'
            safe.args = _log_arg(record.args, snapshot, set(), marker=replacement)
            if isinstance(record.msg, str):
                safe.msg = _log_arg(record.msg, snapshot, set(), marker=replacement)
            else:
                safe.msg = _CLOSED
                safe.args = ()
            for key, value in record.__dict__.items():
                if key not in {'msg', 'args', 'exc_info'}:
                    setattr(safe, key, _log_arg(value, snapshot, set(), marker=replacement))
            if _close_exception(record, snapshot):
                safe.exc_info = None
                safe.exc_text = 'org_secret_exception'
            # The fully formatted output includes args, cached exc_text,
            # filenames, cause/context, notes and custom formatter fields.
            # Actual replacements stay atomic after %r/formatter expansion.
            if handler.formatter is not None and replacement in (handler.formatter._fmt or ''):
                return _CLOSED
            rendered = original(handler, safe)
            result = io.StringIO()
            offset = 0
            while (end := rendered.find(replacement, offset)) >= 0:
                if end > offset:
                    result.write(mask(rendered[offset:end], snapshot))
                result.write(MARKER)
                offset = end + len(replacement)
            if offset < len(rendered):
                result.write(mask(rendered[offset:], snapshot))
            return result.getvalue()
        except Exception:
            return _CLOSED

    closed_format._org_secret_closed = True
    logging.Handler.format = closed_format
