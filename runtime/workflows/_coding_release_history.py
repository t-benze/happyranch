"""Complete fixed-release publication history, SELECT-only and never authority.

The caller owns a coherent snapshot of an independently admitted complete J
schema. This module does not invoke schema validation, package I/O or current
policy. The typed publication provenance contains the original command and
native admission capture; ordinary document provenance stays unchanged.
"""
from __future__ import annotations

import base64
import re
import sqlite3
from dataclasses import dataclass

from runtime.workflows._read_exhaustion import check as _budget_check

from runtime.workflows.coding_authority_history import _Budget

_VALUE_LIMIT = 1048576
# Lexical reservation only. The original strict parsers still decide grammar,
# duplicate keys, canonical bytes and all historical meanings. In particular,
# matching a token here does not admit malformed JSON or escaped controls.
_JSON_TOKEN = re.compile(rb'"(?:[^"\\]|\\[\s\S])*"|[^"{}\[\],:\s]+|[{}\[\],:]|\s+')


def _steps(budget: _Budget, count: int) -> None:
    for _ in range(count):
        budget.step()


def _copies(budget: _Budget, size: int) -> None:
    _check(0 <= size)
    _budget_check(size <= budget.remaining_bytes, _check, budget, 'bytes', size, budget.remaining_bytes)
    budget.consumed += size


def _json_work(raw: bytes, budget: _Budget, *, copies: int, passes: int) -> None:
    """Reserve serialized intermediates and visits BEFORE the pure reader.

    Tokens include every member/key/value, delimiter and whitespace run, even
    in a malformed prefix. Strings stay one lexical token; their whole byte
    length participates in the copy allowance. No decoded tree or token list
    is built here. Copies conservatively include UTF8/JSON/canonical buffers;
    this is finite cooperative work, not a process/SQL memory or time bound.
    """
    _check(type(raw) is bytes and 0 < len(raw) <= _VALUE_LIMIT)
    _copies(budget, copies * len(raw))
    offset = 0
    while True:
        _steps(budget, passes)  # includes terminal and invalid-token attempts
        if offset == len(raw):
            return
        token = _JSON_TOKEN.match(raw, offset)
        _check(token is not None)
        offset = token.end()


def _check(condition: bool) -> None:
    if not condition:
        raise ValueError('coding_release_import_history_invalid')
