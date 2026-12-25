"""Current typed queued storage and sequential native completion-audit proof."""
from __future__ import annotations

import struct
from typing import Any
from dataclasses import dataclass, field

from runtime.workflows.coding_authority_history import CodingAuthorityHistoryError, _Budget, _decoded
from runtime.workflows._read_exhaustion import exhausted
from runtime.workflows.coding_bootstrap import encode_row
from runtime.workflows.coding_saved_records import _canonical

# Literal native tables only. This is a row payload boundary, not a schema filter.


def same(left: Any, right: Any) -> bool:
    if type(left) is float and type(right) is float:
        return struct.pack('>d', left) == struct.pack('>d', right)
    return type(left) is type(right) and (
        left.keys() == right.keys() and all(same(left[k], right[k]) for k in left)
        if type(left) is dict else
        len(left) == len(right) and all(same(a, b) for a, b in zip(left, right, strict=True))
        if type(left) is list else left == right)


@dataclass
class QueuedStorage:
    admitted: dict = field(default_factory=dict)
    runs: dict = field(default_factory=dict)
    owners: dict = field(default_factory=dict)
    callbacks: dict = field(default_factory=dict)
    cancellations: dict = field(default_factory=dict)
    cancellation_comparisons: list = field(default_factory=list)
    cancellation_dependencies: set = field(default_factory=set)
    # Provisional per-graph cutoff; it grants nothing until full return replay.
    return_boundary: str | None = None

    def add(self, table: str, row: dict, *, budget: _Budget | None = None) -> None:
        key = _canonical(encode_row(row))
        if budget is not None:
            budget.keep(len(key) + 512)
        self.admitted.setdefault(table, set()).add(key)

    def matches(self, table: str, row: dict) -> bool:
        return _canonical(encode_row(row)) in self.admitted.get(table, ())


def _sequential_completion_audit(audit: dict, sources: dict[int, dict], budget: _Budget) -> bool:
    """Match only the original native report of one already recognized source.

    Failure leaves the raw row to its original discriminator. No Coding callback
    or graph membership follows from this local proof, even on an exact match.
    """
    from runtime.infrastructure.workflow_coding_schema import _coding_scalar
    from runtime.orchestrator.orchestrator import completion_report_from_result_row
    from runtime.workflows import sequential_start_metadata as guard
    with budget.record():
        try:
            body = guard._json(audit['payload'], budget)
            if type(body.get('decision')) is not dict or body['decision'].get('action') != 'workflow_start':
                return False
            for key, value in body.items():
                guard._step(budget)
                if key == 'decision':
                    continue  # Exact equality below binds the already recognized decision.
                guard._reserve(budget, 512)
                if key == 'manager_self_evaluation' and value is not None:
                    guard._carrier(value, budget)
                if not guard._residual({key: value}, budget, _coding_scalar):
                    return False
            matches = 0
            for source in sources.values():
                guard._step(budget)
                # A source of another task or agent can never match. Skip it before
                # prepaying, or startup cost grows with audits times sources.
                if (audit['task_id'], audit['agent']) != (source['task_id'], source['agent']):
                    continue
                # Pinned reports must match both fields in the typed comparison
                # below. Older unpinned reports still need every possible match.
                if '_result_row_id' in body or '_result_session_id' in body:
                    if (body.get('_result_row_id'), body.get('_result_session_id')) != (
                            source['id'], source['session_id']):
                        continue
                # Prepay the original model/parse and full typed equality workspace.
                # The same original allowance bounds all work within this record.
                size = 0
                for value in source.values():
                    guard._step(budget)
                    if type(value) in (str, bytes):
                        size += len(value)
                guard._reserve(budget, 80 * size + 32768)
                expected = completion_report_from_result_row(source['task_id'], source).model_dump()
                if '_result_row_id' in body or '_result_session_id' in body:
                    expected.update(_result_row_id=source['id'], _result_session_id=source['session_id'])
                _decoded(expected, budget)
                _decoded(body, budget)
                guard._step(budget)
                if same(expected, body):
                    matches += 1
            return matches == 1
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError) as exc:
            # A rejected reservation may leave credit unspent. Neither caller can
            # discover it by probing reserve(0) after a false recognition result.
            if exhausted(exc):
                raise CodingAuthorityHistoryError('coding_authority_history_invalid') from exc
            return False
