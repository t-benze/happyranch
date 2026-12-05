"""Private causal attribution for a failed reservation on an original allowance."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import NoReturn


class ReadExhaustion(ValueError):
    """Internal cause; the enclosing historical error keeps its class and code."""

    def __init__(self, code: str, allowance: object, dimension: str,
                 requested: int | float, remaining: int | float) -> None:
        super().__init__(code)
        self.code = code
        self.allowance = allowance
        self.dimension = dimension
        self.requested = requested
        self.remaining = remaining
        self.journal_charge = bool(getattr(allowance, '_journal_charge', False))
        self.journal_bytes = int(getattr(allowance, '_journal_bytes', 0))
        if self.journal_charge:
            self.journal_bytes += max(0, int(getattr(allowance, 'consumed', 0))
                - int(getattr(allowance, '_journal_start', 0)))


def refuse(error: ValueError, allowance: object, dimension: str,
           requested: int | float, remaining: int | float) -> NoReturn:
    if getattr(allowance, '_settle_records', False) and getattr(allowance, '_record_exhaustion', None) is None:
        allowance._record_exhaustion = error
    raise error from ReadExhaustion(str(error), allowance, dimension, requested, remaining)


def check(condition: bool, original: Callable[[bool], None], allowance: object,
          dimension: str, requested: int | float, remaining: int | float) -> None:
    if not condition:
        try:
            original(False)
        except ValueError as exc:
            refuse(exc, allowance, dimension, requested, remaining)


def exhausted(error: BaseException) -> bool:
    """Follow causal links, including suppressed contexts, never traceback frames."""
    pending, seen = [error], set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ReadExhaustion):
            return True
        pending.extend(item for item in (current.__cause__, current.__context__) if item is not None)
    return False


@contextmanager
def journal_charge(allowance: object) -> Iterator[None]:
    """Attribute existing charges without changing or granting any allowance."""
    nested = bool(getattr(allowance, '_journal_charge', False))
    start = getattr(allowance, 'consumed', 0)
    counters = {key: getattr(allowance, key, 0) for key in ('traversed', 'accepted_rows', 'sql_steps')}
    if not nested:
        allowance._journal_charge = True
        allowance._journal_start = start
    try:
        yield
    finally:
        if not nested:
            allowance._journal_bytes = getattr(allowance, '_journal_bytes', 0) + max(0, allowance.consumed - start)
            for key, before in counters.items():
                attr = '_journal_' + key
                setattr(allowance, attr, getattr(allowance, attr, 0) + max(0, getattr(allowance, key, 0) - before))
            allowance._journal_charge = False
