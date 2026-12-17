"""Private per-dream batches. Writes and owner review use the org writer lock."""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import re

from fastapi import HTTPException

from runtime.daemon.dream_inputs import window
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.database import Database
from runtime.infrastructure.learnings_store import (
    ID_RE, MAX_BODY_BYTES, NOTE_PARSE_ERRORS, InvalidLearningEntry, LearningNotFound, MemoryStore,
    _compaction_timestamp,
)
from runtime.models import DreamStatus, TaskStatus


def _reject(code, status=422):
    raise HTTPException(status, detail={"code": code})


def _validate_reference(mid: object, revision: object, status: int = 422) -> None:
    if not isinstance(mid, str) or not ID_RE.fullmatch(mid):
        _reject("invalid_target", status)
    if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{64}", revision):
        _reject("invalid_revision", status)


def _resolve(store, proposal, *, applying):
    """Check protection on both ends before comparing either content token."""
    status = 409 if applying else 422
    pairs = [("target_id", "revision")]
    if proposal["kind"] == "supersede":
        pairs.append(("replacement_id", "replacement_revision"))
    notes = []
    stale = False
    for key, token in pairs:
        mid = proposal.get(key)
        revision = proposal.get(token)
        _validate_reference(mid, revision, status)
        try:
            path = store._entry_path(mid)
            note, actual = store.read_revision(path)
        except (LearningNotFound, FileNotFoundError, *NOTE_PARSE_ERRORS):
            _reject("stale_revision" if applying else "unknown_target", status)
        if note.provenance == "directive" or note.promoted_to is not None:
            _reject("protected_memory", status)
        # Writers reopen by the stored ID. An alias must resolve to the same file.
        if (not isinstance(note.id, str) or not ID_RE.fullmatch(note.id)
                or note.id[4:] != mid[4:] or store._find_by_id(note.id) != path):
            _reject("stale_revision" if applying else "invalid_target", status)
        stale |= actual != revision
        notes.append(note)
    if applying and stale:
        _reject("stale_revision", 409)
    if len(notes) == 2 and notes[0].id == notes[1].id:
        _reject("invalid_target", status)
    return notes


def _proposal_fields(kind: object) -> set[str] | None:
    fields = {"kind", "target_id", "revision", "evidence"}
    if kind == "correct":
        fields.add("body")
    elif kind == "supersede":
        fields.update(("replacement_id", "replacement_revision"))
    elif kind != "retire":
        return None
    return fields


def _validate_body(body: object) -> None:
    if not isinstance(body, str) or not body.strip() or len(body.encode()) > MAX_BODY_BYTES:
        _reject("invalid_body")


def _evidence_list(evidence: object) -> list:
    if not isinstance(evidence, list) or not evidence:
        _reject("invalid_evidence")
    return evidence


def _validate_evidence_id(tid: object) -> None:
    if not isinstance(tid, str) or not re.fullmatch(r"TASK-[0-9]+", tid):
        _reject("invalid_evidence")


def prepare(db, dream, store, proposals, reflections, *, destinations: list[Path] | None = None):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", dream.id):
        _reject("invalid_dream_id")
    if len(proposals) > 5:
        raise HTTPException(422, detail={"code": "proposal_limit", "maximum": 5})
    # check_batch covers content and intermediate indexes. Also check the
    # ordinary writer's structure and slug constraints before staging a batch.
    slugs = set()
    for item in reflections:
        try:
            store._validate_entry_structure(item)
        except InvalidLearningEntry as exc:
            _reject(exc.code)
        if store._find_by_slug(item.slug, destinations=destinations) or any(
            slug == item.slug or slug.endswith("-" + item.slug) for slug in slugs
        ):
            _reject("slug_exists")
        slugs.add(item.slug)
    start, end = window(dream)
    batch = []
    for n, p in enumerate(proposals, 1):
        kind = p.get("kind")
        allowed = _proposal_fields(kind)
        if allowed is None:
            _reject("invalid_kind")
        if kind == "correct":
            _validate_body(p.get("body"))
        if p.keys() - allowed:
            _reject("invalid_proposal")
        _resolve(store, p, applying=False)
        for tid in _evidence_list(p.get("evidence")):
            _validate_evidence_id(tid)
            task = db.get_task(tid)
            if (task is None or task.assigned_agent != dream.agent_name
                    or task.status != TaskStatus.COMPLETED or not task.completed_at
                    or not start <= _compaction_timestamp(task.completed_at) < end):
                _reject("invalid_evidence")
        batch.append(dict(p, owner=dream.agent_name, dream_id=dream.id,
                          id=f"{dream.id}.{n}", status="pending"))
    return batch


def save(store: MemoryStore, did: str, batch: list[dict]) -> None:
    path = store.root.parent / ".memory-proposals" / (did + ".json")
    try:
        if batch:
            store._atomic_write(path, json.dumps(batch, ensure_ascii=False))
        else:
            # A failed attempt can leave a private stage on a running dream.
            # An empty retry must discard it without creating fresh state.
            path.unlink(missing_ok=True)
    except OSError:
        _reject("proposal_save_failed", 503)


def _published(db, path: Path, owner):
    # Atomic file replacement publishes all rows together. The existing dream
    # terminal flag makes an interrupted completion invisible to owner actions.
    dream = db.get_dream(path.stem)
    if not dream or dream.agent_name != owner or dream.status != DreamStatus.COMPLETED:
        return []
    try:
        batch = json.loads(path.read_bytes())
    except (OSError, ValueError):
        _reject("invalid_proposal_store", 503)
    if any(row["owner"] != owner or row["dream_id"] != dream.id for row in batch):
        _reject("invalid_proposal_store", 503)
    return batch


def pending_count(db: Database, workspace: Path, owner: str) -> int:
    """Advisory task-start snapshot. Each published batch is replaced atomically."""
    root = workspace / ".memory-proposals"
    if not root.is_dir():
        return 0
    count = 0
    for path in root.iterdir():
        if not path.name.endswith(".json"):
            continue
        try:
            batch = _published(db, path, owner)
        except (KeyError, TypeError):
            # Publication checks read owner and dream_id before returning the batch.
            _reject("invalid_proposal_store", 503)
        if not isinstance(batch, list):
            _reject("invalid_proposal_store", 503)
        for n, row in enumerate(batch, 1):
            if n > 5 or row.get("id") != f"{path.stem}.{n}":
                _reject("invalid_proposal_store", 503)
            status = row.get("status")
            fields = _proposal_fields(row.get("kind"))
            if (status not in ("pending", "applied", "dismissed")
                    or fields is None
                    or row.keys() != fields | {"id", "owner", "dream_id", "status"}):
                _reject("invalid_proposal_store", 503)
            try:
                # Escaped surrogates survive json.loads but fail in the owner's response.
                json.dumps(row, ensure_ascii=False, allow_nan=False).encode("utf-8")
                # Reuse submission formats without resolving live notes or tasks.
                _validate_reference(row["target_id"], row["revision"])
                if row["kind"] == "correct":
                    _validate_body(row["body"])
                elif row["kind"] == "supersede":
                    _validate_reference(row["replacement_id"], row["replacement_revision"])
                for tid in _evidence_list(row["evidence"]):
                    _validate_evidence_id(tid)
            except (HTTPException, TypeError, ValueError, RecursionError):
                _reject("invalid_proposal_store", 503)
            if status == "pending":
                count += 1
    return count


def review(org, owner, action, proposal_id):
    workspace = org.root / "workspaces" / owner
    root = workspace / ".memory-proposals"
    if action == "list":
        return {"proposals": [row for path in sorted(root.glob("*.json"))
                              for row in _published(org.db, path, owner) if row["status"] == "pending"]}
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.[1-5]", proposal_id):
        _reject("proposal_not_found", 404)
    path = root / (proposal_id.split(".")[0] + ".json")
    if not path.is_file():
        _reject("proposal_not_found", 404)
    batch = _published(org.db, path, owner)
    row = next((p for p in batch if p["id"] == proposal_id), None)
    if not row:
        _reject("proposal_not_found", 404)
    if action == "show":
        return row
    if row["status"] != "pending":
        _reject("proposal_already_decided", 409)
    store = MemoryStore(workspace / "memory", for_dream=True)
    if action == "apply":
        try:
            _apply(store, AuditLogger(org.db), row)
        except InvalidLearningEntry as exc:
            _reject(exc.code, 409)
    row["status"] = "applied" if action == "apply" else "dismissed"
    save(store, row["dream_id"], batch)
    return row


def _apply(store, audit, row):
    target, *others = _resolve(store, row, applying=True)
    owner, did = row["owner"], row["dream_id"]
    reason = "owner approved retirement"
    if row["kind"] == "retire":
        _, prior = store.set_lifecycle(target.id, "evicted", agent=owner, reason=reason)
        store.regenerate_index()
        audit.log_memory_lifecycle_changed(agent=owner, id=target.id, from_lifecycle=prior,
            to_lifecycle="evicted", reason=reason, source="dream", dream_id=did)
        return
    if others:
        successor = others[0]
        if (target.lifecycle != "valid" or successor.lifecycle != "valid"
                or successor.supersedes
                or store.current_replacement(target.id, store._entry_path(target.id),
                                             proposed_successor=successor.id) != successor.id):
            _reject("replacement_conflict", 409)
        update = replace(successor, supersedes=target.id)
    else:
        # Omit the old link so update_entry preserves it without re-retiring
        # an unrelated predecessor.
        update = replace(target, body=row["body"], supersedes=None)
    written = store.update_entry(update.id, update, agent=owner)
    store.regenerate_index()
    if others:
        audit.log_memory_lifecycle_changed(agent=owner, id=target.id, from_lifecycle="valid",
            to_lifecycle="superseded", reason=f"superseded by {written.id}", source="dream", dream_id=did)
    audit.log_memory_updated(agent=owner, id=written.id, slug_changed=False, dream_id=did)
