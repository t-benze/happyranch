"""Exact UTF-8 matching over immutable current-value snapshots.

No names, fingerprints, match positions or input-bearing diagnostics leave this
module. Callers retain the snapshot only for their content admission.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import heapq
from collections.abc import Iterable, Iterator

from runtime.org_secrets.names import SecretError

BLOCK_BYTES = 256 * 1024
MARKER = '[REDACTED_ORG_SECRET]'


@dataclass(frozen=True)
class Snapshot:
    revision: int
    availability: str
    values: tuple[bytes, ...] = field(repr=False)

    def contains(self, chunks: Iterable[bytes]) -> bool:
        if not self.values:
            return False
        overlap = max(map(len, self.values)) - 1
        carry = b''
        for chunk in chunks:
            for offset in range(0, len(chunk), BLOCK_BYTES):
                window = carry + chunk[offset:offset + BLOCK_BYTES]
                if any(window.find(value) >= 0 for value in self.values):
                    return True
                carry = window[-overlap:] if overlap else b''
        return False


def utf8_chunks(text: str) -> Iterator[bytes]:
    # At most four UTF-8 bytes per Python character. Never encode a whole post.
    try:
        for offset in range(0, len(text), BLOCK_BYTES // 4):
            yield text[offset:offset + BLOCK_BYTES // 4].encode('utf-8')
    except UnicodeError:
        raise SecretError('invalid_request', 422) from None


def text_leaves(value: object) -> Iterator[str | bytes]:
    """Iterative traversal; independent fields never share a matching window."""
    pending = [iter((value,))]
    while pending:
        try:
            item = next(pending[-1])
        except StopIteration:
            pending.pop()
            continue
        if isinstance(item, (str, bytes)):
            yield item
        elif isinstance(item, dict):
            pending.append(iter(part for pair in item.items() for part in pair))
        elif isinstance(item, (list, tuple)):
            pending.append(iter(item))


def replace_spans(text: str, snapshot: Snapshot) -> str:
    """Replace unions of original matching spans, including overlaps.

    Probe metadata is bounded by its existing schema. The heap holds one next
    hit per value, never a list of all occurrences. Replacement bytes are never
    searched. D2 can reuse this helper for bounded diagnostic projections.
    """
    raw = text.encode('utf-8')
    heap = []
    for index, value in enumerate(snapshot.values):
        start = raw.find(value)
        if start >= 0:
            heapq.heappush(heap, (start, index))
    if not heap:
        return text
    output = bytearray()
    copied = 0
    left = right = -1
    while heap:
        start, index = heapq.heappop(heap)
        value = snapshot.values[index]
        end = start + len(value)
        if left < 0:
            left, right = start, end
        elif start < right:
            right = max(right, end)
        else:
            output.extend(raw[copied:left])
            output.extend(MARKER.encode())
            copied = right
            left, right = start, end
        following = raw.find(value, start + 1)
        if following >= 0:
            heapq.heappush(heap, (following, index))
    output.extend(raw[copied:left])
    output.extend(MARKER.encode())
    output.extend(raw[right:])
    return output.decode('utf-8')
