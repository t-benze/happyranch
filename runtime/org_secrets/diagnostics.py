"""Best-effort exact masking, bounded to one invocation's delivered values."""
from __future__ import annotations

from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import Callable, Iterable, Mapping, ParamSpec, TypeVar

from runtime.org_secrets.matching import Snapshot

_VALUES: ContextVar[list[str] | None] = ContextVar('org_secret_diagnostics', default=None)
_ROOT: ContextVar[list[Path] | None] = ContextVar('org_secret_diagnostic_root', default=None)
_P = ParamSpec('_P')
_R = TypeVar('_R')


class SessionEnvironment(dict[str, str]):
    """Launch environment carrying in-memory diagnostic custody, never serialized."""

    def __init__(self, env: Mapping[str, str], values: Iterable[str], *, org_root: Path | None = None) -> None:
        super().__init__(env)
        self.secret_values = tuple(values)
        self.org_root = org_root


def activate_environment(env: Mapping[str, str] | None) -> None:
    values = _VALUES.get()
    roots = _ROOT.get()
    if roots is not None and getattr(env, 'org_root', None) is not None:
        roots[:] = [env.org_root]
    if values is not None:
        for value in getattr(env, 'secret_values', ()):
            if value and value not in values:
                values.append(value)


def mask_text(text: str) -> str:
    roots = _ROOT.get()
    return _mask_text(text, _VALUES.get(), roots[0] if roots else None)


def session_masker() -> Callable[[str], str]:
    """Retain this attempt's custody for cleanup callbacks on another thread."""
    values = _VALUES.get()
    roots = _ROOT.get()
    return lambda text: _mask_text(text, values, roots[0] if roots else None)


def _snapshot(values: list[str] | None, root: Path | None) -> Snapshot:
    from runtime.org_secrets.output import published_snapshot

    current = published_snapshot(root) if root is not None else Snapshot(0, 'available', ())
    return Snapshot(current.revision, current.availability, tuple(dict.fromkeys(
        current.values + tuple(value.encode('utf-8') for value in values or ()))))


def usage_projection(raw: str) -> str:
    from runtime.org_secrets.output import mask_usage

    roots = _ROOT.get()
    return mask_usage(raw, _snapshot(_VALUES.get(), roots[0] if roots else None))


def _mask_text(text: str, values: list[str] | None, root: Path | None = None) -> str:
    from runtime.org_secrets.matching import replace_spans
    from runtime.org_secrets.output import mask

    if not text:
        return text
    snapshot = _snapshot(values, root)
    if snapshot.availability == 'store_unavailable':
        return mask(text, snapshot)
    return replace_spans(text, snapshot, marker='[REDACTED]')


def session_diagnostics(*, new_session: bool = False) -> Callable[[Callable[_P, _R]], Callable[_P, _R]]:
    """Start custody per host invocation; nested executor parsing shares it."""
    def decorate(function: Callable[_P, _R]) -> Callable[_P, _R]:
        """Keep custody through result/error construction; discard on invocation exit."""
        @wraps(function)
        def scoped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
            token = _VALUES.set([]) if new_session or _VALUES.get() is None else None
            root_token = _ROOT.set([]) if token is not None else None
            try:
                return function(*args, **kwargs)
            except Exception as exc:
                # Preserve control types and original traceback/chaining. Scrub
                # nested causes too, because callers may save exception traces.
                pending, seen = [exc], set()
                while pending:
                    error = pending.pop()
                    if id(error) in seen:
                        continue
                    seen.add(id(error))
                    original = str(error)
                    # Preserve Slice A's exception custody; current-value
                    # masking belongs to output, never native exception args.
                    masked = _mask_text(original, _VALUES.get())
                    if masked != original:
                        error.args = (masked,)
                    for name in ('filename', 'filename2', 'strerror'):
                        value = getattr(error, name, None)
                        if isinstance(value, str):
                            setattr(error, name, _mask_text(value, _VALUES.get()))
                    if getattr(error, '__notes__', None):
                        error.__notes__ = [_mask_text(note, _VALUES.get()) for note in error.__notes__]
                    pending.extend(e for e in (error.__cause__, error.__context__) if e is not None)
                raise
            finally:
                if token is not None:
                    _VALUES.reset(token)
                    _ROOT.reset(root_token)
        return scoped
    return decorate
