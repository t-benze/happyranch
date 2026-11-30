"""SELECT-only version-aware mapping/original native admission closure.

Caller admits the complete native/J schema and owns one coherent SQLite read
transaction/connection/lock with raw native values for the entire call. This
reader establishes saved grammar, original operation/generation prefix and
historical admission/publication/native containment and, for custody records
only, original setup closure. Agent-read role records never inherit custody. No current default,
grant, task/SID/policy/source-rule/capability/J graph authenticity is asserted.
No current pointer, roster, cache, filesystem, objects or network is read.
"""
from __future__ import annotations

import base64
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from runtime.workflows._read_exhaustion import check as _budget_check

from runtime.workflows.coding_authority_history import SetupIssuanceHistory, _Budget, _SetupHistoryReader, _canonical, _capture_admission, _digest, _integer, _bounded_rows, _decoded, _token
from runtime.workflows.coding_saved_records import read_saved_mapping_record

_RELEASE = 'release/happyranch/coding'
_ROW_LIMIT = 1024
_REFUSAL = 'coding_mapping_history_invalid'
_TYPES = ('text', 'text', 'text', 'integer', 'text', 'text', 'text',
          'blob', 'text', 'text')


class CodingMappingHistoryError(ValueError):
    """Category-only refusal without private record/SQL diagnostics."""


@dataclass(frozen=True)
class HistoricalCodingMapping:
    """All ten original native columns, command bytes and setup closures.

    storage_classes retains original typeof evidence; full saved bytes include
    the capture, M roots and adoption records, without attesting live stores.
    setup_histories follow M repository order and end at each exact issue.
    """

    mapping_id: str
    org_slug: str
    release_identity: str
    generation: int
    principal: str
    operation_key: str
    request_digest: str
    mapping_bytes: bytes
    mapping_digest: str
    created_at: str
    storage_classes: tuple[str, ...]
    command_bytes: bytes
    setup_histories: tuple[SetupIssuanceHistory, ...]
    source_capture: object


@dataclass(frozen=True)
class CodingMappingHistory:
    """Contiguous historical prefix, never a current default/entitlement."""

    mappings: tuple[HistoricalCodingMapping, ...]

    @property
    def selected(self) -> HistoricalCodingMapping:
        return self.mappings[-1]


def _check(condition: bool) -> None:
    if not condition:
        raise CodingMappingHistoryError(_REFUSAL)
