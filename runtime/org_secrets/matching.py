"""Exact UTF-8 matching over immutable current-value snapshots.

No names, fingerprints, match positions or input-bearing diagnostics leave this
module. Callers retain the snapshot only for their content admission.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import heapq
from collections.abc import Iterable, Iterator

from runtime.infrastructure.attachment_allocation_gauge import gauge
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
        with gauge.lease() as allocation:
            allocation.buffers(*self.values)
            for chunk in chunks:
                for offset in range(0, len(chunk), BLOCK_BYTES):
                    piece = chunk[offset:offset + BLOCK_BYTES]
                    window = carry + piece
                    # Slices/concatenations can alias chunk or other owners;
                    # the gauge counts distinct live storage once.
                    allocation.buffers(*self.values, chunk, carry, piece, window)
                    if any(window.find(value) >= 0 for value in self.values):
                        return True
                    following = window[-overlap:] if overlap else b''
                    allocation.buffers(*self.values, chunk, carry, piece, window, following)
                    carry = following
                    del piece, window, following
                    allocation.buffers(*self.values, chunk, carry)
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


def covered_spans(raw: bytes, values: tuple[bytes, ...]) -> Iterator[tuple[int, int]]:
    """Ordered unions, one heap candidate per value, including overlaps."""
    heap = []
    for index, value in enumerate(values):
        start = raw.find(value)
        if start >= 0:
            heapq.heappush(heap, (start, index))
    left = right = -1
    while heap:
        start, index = heapq.heappop(heap)
        value = values[index]
        end = start + len(value)
        if left < 0:
            left, right = start, end
        elif start < right:
            right = max(right, end)
        else:
            yield left, right
            left, right = start, end
        following = raw.find(value, start + 1)
        if following >= 0:
            heapq.heappush(heap, (following, index))
    if left >= 0:
        yield left, right


class StreamingMasker:
    """Mask original offsets, retaining at most L-1 raw bytes between writes.

    An emitted union keeps only its end coordinate, including through an
    arbitrarily long chain of overlaps. Replacement bytes are never searched.
    Exhaust each iterator before feeding another block (sink backpressure).
    """

    def __init__(self, snapshot: Snapshot, *, marker: str = MARKER) -> None:
        self.snapshot = snapshot
        self.marker = marker.encode('utf-8')
        self.pending = b''
        self._offset = 0
        self._covered_until = 0

    def feed(self, chunk: bytes, snapshot: Snapshot | None = None, *, eof: bool = False) -> Iterator[bytes]:
        latest = snapshot if snapshot is not None else self.snapshot
        if latest.availability == 'store_unavailable':
            suppressed = bool(chunk or self.pending)
            self.pending = b''
            self.snapshot = latest
            self._offset = self._covered_until = 0
            if suppressed:
                yield b'org_secret_diagnostic_unavailable'
            return
        # Only the pending revision window sees old+latest. No value history.
        values = tuple(dict.fromkeys(self.snapshot.values + latest.values))
        self.snapshot = latest
        overlap = max(map(len, values), default=1) - 1
        for offset in range(0, max(1, len(chunk)), BLOCK_BYTES):
            window = self.pending + chunk[offset:offset + BLOCK_BYTES]
            final = eof and offset + BLOCK_BYTES >= len(chunk)
            watermark = len(window) if final else max(0, len(window) - overlap)
            cursor = min(len(window), max(0, self._covered_until - self._offset))
            output = bytearray()
            for left, right in covered_spans(window, values):
                if right <= cursor:
                    continue
                if left >= watermark:
                    break
                if left >= cursor:
                    output.extend(window[cursor:left])
                    output.extend(self.marker)
                cursor = max(cursor, right)
                self._covered_until = self._offset + cursor
                if len(output) >= BLOCK_BYTES:
                    yield bytes(output)
                    output.clear()
            if cursor < watermark:
                output.extend(window[cursor:watermark])
            if output:
                yield bytes(output)
            self.pending = window[watermark:]
            self._offset += watermark
            values = latest.values
            overlap = max(map(len, values), default=1) - 1


def replace_spans(text: str, snapshot: Snapshot, *, marker: str = MARKER) -> str:
    """Replace original span unions with bounded incremental UTF-8 encoding."""
    masker = StreamingMasker(snapshot, marker=marker)
    result = bytearray()
    for chunk in utf8_chunks(text):
        for part in masker.feed(chunk):
            result.extend(part)
    for part in masker.feed(b'', eof=True):
        result.extend(part)
    return result.decode('utf-8')
