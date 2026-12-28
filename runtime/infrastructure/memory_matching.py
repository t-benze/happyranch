"""Local comparison of one already screened snapshot of memory vectors."""
from __future__ import annotations

from collections.abc import Mapping
import math
import sys
from time import monotonic

from runtime.infrastructure.memory_embeddings import MAX_WIDTH

_MAX_CANDIDATES = 1024
_MIN_COSINE = 0.80  # Provisional, inclusive. No provider calibration.
_Vector = list[float] | tuple[float, ...]


def _unit_vector(values: _Vector, width: int | None = None) -> list[float] | None:
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= MAX_WIDTH:
        return None
    if width is not None and len(values) != width:
        return None
    if any(type(v) not in (float, int) for v in values):
        return None
    try:
        norm = math.hypot(*values)
    except OverflowError:
        return None
    if not norm or not math.isfinite(norm):
        return None
    # A subnormal norm can lose enough precision to change the direction score.
    if norm < sys.float_info.min:
        values = [v / norm for v in values]
        norm = math.hypot(*values)
    return [v / norm for v in values]


def rank_memory_vectors(
    query: _Vector, candidates: Mapping[str, _Vector], *, deadline: float,
) -> tuple[str, ...]:
    """Return strong IDs for revalidation, or none if the caller's budget expires."""
    if type(deadline) not in (int, float) or not monotonic() < deadline < math.inf:
        return ()
    if len(candidates) > _MAX_CANDIDATES:
        return ()
    direction = _unit_vector(query)
    if direction is None:
        return ()

    matches: list[tuple[float, str]] = []
    for note_id, vector in candidates.items():
        if monotonic() >= deadline:
            return ()
        note = _unit_vector(vector, len(direction))
        if note is None:
            continue
        # Use the same precision for the floor and ties despite normalization noise.
        score = round(math.sumprod(direction, note), 15)
        if score >= _MIN_COSINE:
            matches.append((-score, note_id))

    ordered = tuple(note_id for _, note_id in sorted(matches))
    return ordered if monotonic() < deadline else ()
