"""Private masked staging for a scheduled callback's public Markdown projection."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from runtime.org_secrets.matching import MARKER, covered_spans
from runtime.org_secrets.names import SecretError
from runtime.org_secrets.output import current_snapshot, published_snapshot

if TYPE_CHECKING:
    from runtime.infrastructure.database import Database
    from runtime.org_secrets.matching import Snapshot

logger = logging.getLogger(__name__)
_CLOSE = b"---\n\n"
_MARKER = MARKER.encode()


def _render(data: bytes, layout: list[int], snapshot: Snapshot) -> tuple[bytes, list[int]]:
    """Layout records the prose start and generated marker starts in output bytes."""
    if snapshot.availability == "store_unavailable":
        raise SecretError("store_unavailable", 503)
    start = layout[0]
    end = len(data) - 1
    if not (0 < start <= end and data.startswith(b"---\n")
            and data.endswith(b"\n" + _CLOSE, 0, start) and data.endswith(b"\n")):
        raise SecretError("store_unavailable", 503)

    # Scan contiguous original bytes, including both formatting boundaries.
    # Only replace the prose intersection. A bound replacement is opaque,
    # even when a current value matches part of its spelling.
    result = bytearray(data[:start])
    updated = [start]
    cursor = start
    offset = 0
    for stop in [*layout[1:], None]:
        if stop is not None and not (cursor <= stop < end and data.startswith(_MARKER, stop)):
            raise SecretError("store_unavailable", 503)
        for left, right in covered_spans(data[offset:stop], snapshot.values):
            left, right = max(start, offset + left), min(end, offset + right)
            if left < right:
                result.extend(data[cursor:left])
                updated.append(len(result))
                result.extend(_MARKER)
                cursor = right
        result.extend(data[cursor:end if stop is None else stop])
        if stop is not None:
            updated.append(len(result))
            result.extend(_MARKER)
            offset = cursor = stop + len(_MARKER)
    result.extend(b"\n")
    return bytes(result), updated


def _replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".spawn-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def _binding(db: Database, target: Path, receipt: int, layout: int | list[int], data: bytes) -> str | None:
    """Bind staged bytes to the exact committed dispatch, even across ID reuse.

    Only the stable success history is needed after a repeat is edited, claimed
    or fails again. The existing receipts are evidence, never a rendering source.
    """
    key = target.stem
    wake = target.parent.name == "work_hours"
    prefix = "work_hour" if wake else "schedule"
    rows = db.execute(
        "SELECT * FROM audit_log WHERE id BETWEEN ? AND ? ORDER BY id",
        (receipt - 1, receipt),
    ).fetchall()
    if len(rows) != 2 or any(row["task_id"] != key or row["action"] != f"{prefix}_{action}"
                             for row, action in zip(rows, ("spawned", "completed"))):
        return None
    if wake:
        source = db.execute(
            "SELECT agent_name, spawned_task_ids, spawned_task_count, ended_at, summary, "
            "local_date, slot, mode, scheduled_for, routine_count FROM work_hours "
            "WHERE id=? AND status='completed' AND transcript_path=?", (key, str(target)),
        ).fetchone()
    else:
        source = db.execute(
            "SELECT agent_name, spawned_task_ids, fire_count, last_fired_at FROM schedules "
            "WHERE id=? AND transcript_path=?", (key, str(target)),
        ).fetchone()
    if source is None or any(row["agent"] != source["agent_name"] for row in rows):
        return None
    ids = json.loads(source["spawned_task_ids"])
    if not ids or json.loads(rows[0]["payload"])["task_ids" if wake else "spawned_task_ids"] != (
        ids if wake else ids[-1:]
    ):
        return None
    root = db.execute("SELECT created_at FROM tasks WHERE id=?", (ids[-1],)).fetchone()
    if root is None:
        return None
    # A terminal schedule writes its end/expiry/fault immediately before
    # spawned. The mutable source may already be firing again at repair time.
    branch = None
    if not wake:
        branch = db.execute(
            "SELECT action, payload FROM audit_log WHERE id=? AND task_id=? AND agent=? "
            "AND action IN ('schedule_fired','schedule_expired','schedule_failed')",
            (receipt - 2, key, source["agent_name"]),
        ).fetchone()
    # Bind every region exempt from re-masking to this winner and exact file.
    evidence = [layout, tuple(source), root[0], tuple(branch) if branch else None,
                *(tuple(row) for row in rows)]
    return hashlib.sha256(json.dumps(evidence).encode() + b"\0" + data).hexdigest()


@dataclass
class Publication:
    db: Database
    target: Path
    stage: Path | None = None

    def save(self, receipt: int, data: bytes, layout: list[int]) -> None:
        with self.db._lock:
            digest = _binding(self.db, self.target, receipt, layout, data)
        if digest is None:
            raise ValueError("missing scheduled dispatch evidence")
        # One slot per final receipt. A rolled-back SQLite id can be allocated
        # again. Its new writer always replaces the abandoned staged bytes.
        stage = self.target.parent / ".pending" / f"{self.target.stem}.{receipt}"
        if stage.parent.is_symlink() or self.target.parent.is_symlink():
            raise ValueError("invalid scheduled transcript directory")
        self.stage = stage
        _replace(stage, f"{digest} {json.dumps(layout)}\n".encode() + data)

    def publish(self, *, aborted: bool = False) -> None:
        if self.stage is None:
            return
        try:
            if self.stage.is_symlink() or not self.stage.is_file():
                return
            receipt = int(self.stage.suffix[1:])
            metadata, data = self.stage.read_bytes().split(b"\n", 1)
            digest, encoded = metadata.decode().split(" ", 1)
            layout = json.loads(encoded)
            # Callers hold org.db_lock or run at joined startup before serving.
            # No other successful callback can supersede this file during I/O.
            with self.db._lock:
                if self.db.in_transaction:
                    raise RuntimeError("publication before commit")
                expected = _binding(self.db, self.target, receipt, layout, data)
            if expected != digest:
                self.stage.unlink()  # abandoned, corrupted or superseded
                return
            if aborted:
                return  # uncertain commit, retain the verified repair input
            if isinstance(layout, int):
                # Older stages bound only a character count before the closing
                # delimiter. No marker in them has proven provenance.
                layout = [len(data.decode()[:layout].encode()) + len(_CLOSE)]
            safe, updated = _render(data, layout, published_snapshot(self.target.parent.parent))
            if updated != layout:
                # Persist additional protection even if replace fails again.
                self.save(receipt, safe, updated)
            _replace(self.target, safe)
            self.stage.unlink()
        except Exception:
            # Never log the exception or the summary, or undo committed delivery.
            logger.warning("Scheduled transcript publication deferred for %s", self.target.stem)


def write_transcript(target: Path, header: dict, summary: str, *,
                     pending: Publication | None, receipt: int) -> Path:
    root = target.parent.parent
    snapshot = current_snapshot(root) if pending is None else published_snapshot(root)
    native = f"---\n{yaml.safe_dump(header, sort_keys=False)}".encode() + _CLOSE
    rendered, layout = _render(native + summary.encode() + b"\n", [len(native)], snapshot)
    if pending is None:
        _replace(target, rendered)
    else:
        pending.save(receipt, rendered, layout)
    return target


def recover_transcripts(root: Path, db: Database) -> None:
    """Existing joined startup source pass, before any source worker."""
    for folder in ("schedules", "work_hours"):
        directory = root / folder / ".pending"
        try:
            if directory.parent.is_symlink() or directory.is_symlink() or not directory.is_dir():
                continue
            refreshed = False
            for path in directory.iterdir():
                if path.suffix[1:].isdecimal() and not path.name.startswith("."):
                    if not refreshed:
                        current_snapshot(root)
                        refreshed = True
                    target = directory.parent / f"{path.stem}.md"
                    Publication(db, target, path).publish()
        except OSError:
            logger.warning("Scheduled transcript recovery deferred for %s", folder)
