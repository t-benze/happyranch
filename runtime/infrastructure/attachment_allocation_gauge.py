"""Process-local attachment payload bytes; no content or request history.

Only currently held buffer identities are retained, until their last lease
ends. Aliases across owners/domains count once, under the first live domain.
Allocator overhead/capacity, framework internals and OS buffers are excluded.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from queue import Empty, SimpleQueue
import threading
from typing import Iterator

DOMAINS = ("upload_ingress", "upload_processing", "legacy_multipart",
           "stream_read", "send_scan", "bookkeeping")
_domain: ContextVar[str | None] = ContextVar("attachment_allocation_domain", default=None)


class AllocationGauge:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._current = dict.fromkeys(DOMAINS, 0)
        self._peak = dict.fromkeys(DOMAINS, 0)
        self._total = self._total_peak = 0
        # Live storage only: (first owning domain, payload length, lease count).
        # Entries disappear at last release; buffers live on the owner leases.
        self._buffers: dict[int, tuple[str, int, int]] = {}
        # Finalizers enqueue metadata only, never leases or payload buffers.
        self._pending: SimpleQueue[tuple[str, int, tuple[int, ...]]] = SimpleQueue()

    def lease(self, domain: str | None = None) -> AllocationLease:
        selected = domain if domain is not None else _domain.get()
        if selected is not None and selected not in self._current:
            raise ValueError("unknown attachment allocation domain")
        return AllocationLease(self, selected)

    def _adjust(self, domain: str, delta: int) -> None:
        self._current[domain] += delta
        self._total += delta

    def _peaks(self) -> None:
        for name in DOMAINS:
            self._peak[name] = max(self._peak[name], self._current[name])
        self._total_peak = max(self._total_peak, self._total)

    def _drop(self, key: int) -> None:
        domain, size, owners = self._buffers[key]
        if owners == 1:
            del self._buffers[key]
            self._adjust(domain, -size)
        else:
            self._buffers[key] = (domain, size, owners - 1)

    def _drain(self) -> None:
        # Called under _lock before any observation or accounting mutation.
        while True:
            try:
                domain, size, keys = self._pending.get_nowait()
            except Empty:
                return
            self._adjust(domain, -size)
            for key in keys:
                self._drop(key)

    def snapshot(self) -> dict:
        with self._lock:
            self._drain()
            result = {"current_bytes": self._total, "peak_bytes": self._total_peak,
                    "domains": {name: {"current_bytes": self._current[name], "peak_bytes": self._peak[name]}
                                for name in DOMAINS}}
            # Constructing the containers can GC-finalize a lease under _lock.
            # Drain again, then refresh existing fields without GC-tracked
            # allocations (even a for-loop iterator could trigger another GC).
            self._drain()
            result["current_bytes"] = self._total
            result["peak_bytes"] = self._total_peak
            index = 0
            while index < len(DOMAINS):
                name = DOMAINS[index]
                result["domains"][name]["current_bytes"] = self._current[name]
                result["domains"][name]["peak_bytes"] = self._peak[name]
                index += 1
            return result


class AllocationLease:
    """Exactly-once release, including an owner value object's final release.

    Use with for requests/workers. buffers() replaces the held storage set;
    include old and new copies together at a copy boundary, then drop the old.
    resize() accounts for a numeric payload and forgets held buffers.
    """
    def __init__(self, gauge: AllocationGauge, domain: str | None) -> None:
        self._gauge, self._domain = gauge, domain
        self._bytes = 0
        self._held: dict[int, bytes | bytearray] = {}
        self._closed = False

    def resize(self, size: int) -> None:
        if type(size) is not int or size < 0:
            raise ValueError("invalid attachment allocation size")
        gauge = self._gauge
        with gauge._lock:
            gauge._drain()
            if self._closed or self._domain is None:
                return
            for key in self._held:
                gauge._drop(key)
            self._held.clear()
            gauge._adjust(self._domain, size - self._bytes)
            self._bytes = size
            gauge._peaks()

    def buffers(self, *buffers: bytes | bytearray) -> None:
        if self._domain is None:
            return
        held = {id(value): value for value in buffers if value}
        gauge = self._gauge
        with gauge._lock:
            gauge._drain()
            if self._closed or self._domain is None:
                return
            gauge._adjust(self._domain, -self._bytes)
            self._bytes = 0
            for key in self._held.keys() - held.keys():
                gauge._drop(key)
            for key, value in held.items():
                if key not in gauge._buffers:
                    gauge._buffers[key] = (self._domain, len(value), 1)
                    gauge._adjust(self._domain, len(value))
                else:
                    domain, size, owners = gauge._buffers[key]
                    gauge._buffers[key] = (domain, len(value), owners + (key not in self._held))
                    gauge._adjust(domain, len(value) - size)
            self._held = held
            gauge._peaks()

    def close(self) -> None:
        gauge = self._gauge
        with gauge._lock:
            gauge._drain()
            if self._closed:
                return
            self._closed = True
            if self._domain is not None:
                gauge._adjust(self._domain, -self._bytes)
                for key in self._held:
                    gauge._drop(key)
            self._held.clear()
            self._bytes = 0

    def __enter__(self) -> AllocationLease:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __del__(self) -> None:
        # GC can run on a thread already holding _lock, even mid-mutation.
        # SimpleQueue.put is reentrant and never blocks; only locked operations
        # change accounting, so finalization cannot interrupt those mutations.
        if self._closed:
            return
        self._closed = True
        if self._domain is not None:
            self._gauge._pending.put((self._domain, self._bytes, tuple(self._held)))
        self._held.clear()
        self._bytes = 0


gauge = AllocationGauge()


@contextmanager
def allocation_domain(domain: str) -> Iterator[None]:
    """Attribute matcher temporaries only while called by an attachment owner."""
    if domain not in DOMAINS:
        raise ValueError("unknown attachment allocation domain")
    token = _domain.set(domain)
    try:
        yield
    finally:
        _domain.reset(token)
