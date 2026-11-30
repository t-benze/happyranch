"""Strict JSON, canonical bytes and typed validation shared by current readers."""
from __future__ import annotations

import hashlib
import json




class CodingSavedRecordError(ValueError):
    """Categorical saved-data refusal, with no raw private input in the error."""


def _check(condition: bool) -> None:
    if not condition:
        raise CodingSavedRecordError('coding_saved_record_invalid')


def _pairs(pairs: list[tuple[str, object]]) -> dict:
    value = {}
    for key, item in pairs:
        _check(key not in value)
        value[key] = item
    return value


def _constant(_: str) -> object:
    raise CodingSavedRecordError('coding_saved_record_invalid')


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf8')


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _array(value: object, maximum: int, *, minimum: int = 0) -> list:
    _check(type(value) is list and minimum <= len(value) <= maximum)
    return value


def _distinct(values: list) -> None:
    preimages = [_canonical(value) for value in values]
    _check(len(set(preimages)) == len(preimages))


def _path(value: object) -> None:
    _check(type(value) is str)
    if value == '.':
        return
    try:
        raw = value.encode('utf8')
        parts = value.split('/')
        _check(0 < len(raw) <= 4096 and len(parts) <= 64
               and all(part not in ('', '.', '..') and part.casefold() != '.git' for part in parts)
               and not any(ord(c) < 32 or ord(c) == 127 for c in value) and '\\' not in value)
    except UnicodeError as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _paths(value: object) -> None:
    items = _array(value, 64)
    for item in items:
        _path(item)
    _distinct(items)
