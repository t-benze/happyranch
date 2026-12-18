"""Digest-bound KB maintenance under the org DB and KB writer gates."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
import json
import os
import re
from typing import NoReturn

from fastapi import HTTPException

from runtime.daemon.org_state import OrgState
from runtime.infrastructure.kb_inventory import (
    actionable, analyze, canonical, children, digest, fingerprint, inventory, normalize_lines, promoted, read_bytes,
)
from runtime.infrastructure.kb_store import KBEntry, KBStore, KBWrite, SLUG_RE
from runtime.org_secrets.content import admit, command_time
from runtime.org_secrets.names import SecretError


def refuse(code: str = "kb_plan_invalid", status: int = 422, **fields: object) -> NoReturn:
    raise HTTPException(status, detail=dict(code=code, **fields))


def stale() -> NoReturn:
    refuse("kb_plan_stale", 409)


def validate(actions: list, entries: dict[str, KBEntry]) -> None:
    sources = set()
    for row in actions:
        if not isinstance(row, dict) or set(row) - {"slug", "survivor_slug", "reason", "evidence"}:
            refuse()
        source, target = row.get("slug"), row.get("survivor_slug")
        reason, evidence = row.get("reason"), row.get("evidence", "")
        if (not isinstance(source, str) or not isinstance(target, str) or not isinstance(evidence, str)
                or not actionable(source) or not actionable(target)
                or source not in entries or target not in entries or source in sources
                or reason not in ("duplicate", "superseded", "contradicted") or len(evidence) > 2048):
            refuse()
        if reason == "duplicate":
            key = fingerprint(entries[source])
            if not key[1] or key != fingerprint(entries[target]):
                refuse()
        elif not evidence.strip():
            refuse()
        sources.add(source)
    if any(row["survivor_slug"] in sources for row in actions):
        refuse()


def archive_id(run: str, slug: str) -> str:
    return digest([run, slug])


def manifest(org: OrgState, aid: str) -> dict:
    if not isinstance(aid, str) or not re.fullmatch("[a-f0-9]{64}", aid):
        refuse()
    retired = org.root / "kb/.retired"
    folder = retired / aid
    if retired.is_symlink() or folder.is_symlink():
        refuse()
    data = json.loads(read_bytes(folder / "manifest.json"))
    if (not isinstance(data, dict) or data.get("org") != org.slug or data.get("archive_id") != aid
            or not SLUG_RE.fullmatch(data["survivor_slug"])
            or not SLUG_RE.fullmatch(data["slug"]) or archive_id(data["run_id"], data["slug"]) != aid
            or data.pop("checksum") != digest(data)):
        refuse()
    return data


def retired_link(org: OrgState, slug: str) -> dict | None:
    """A completed move is visible even before its SQLite audit commits."""
    if not SLUG_RE.fullmatch(slug):
        return None
    retired = org.root / "kb/.retired"
    if retired.is_symlink():
        return None
    # A restore can commit before its retired hard link disappears. Filter
    # reversals, rather than requiring a retirement audit (moves precede it).
    restored = {e["payload"]["archive_id"] for e in org.db.get_audit_logs("kb:" + slug)
                if e["action"] == "kb_restored"}
    for path in retired.glob(f"*/{slug}.md"):
        if path.parent.name in restored:
            continue
        try:
            data = manifest(org, path.parent.name)
            if data["slug"] == slug and sha256(read_bytes(path)).hexdigest() == data["before_sha256"]:
                return dict(code="kb_entry_retired", survivor_slug=data["survivor_slug"],
                            archive_id=data["archive_id"])
        except (HTTPException, KeyError, OSError, TypeError, ValueError):
            continue
    return None


class Maintenance:
    def __init__(self, org: OrgState, authorize: Callable[[], str]) -> None:
        self.org = org
        self.db = org.db
        self.authorize = authorize
        self.actor = authorize()
        self.store = KBStore(org.root / "kb")
        self.retired = self.store.root / ".retired"

    def check(self, *values: object) -> None:
        admit(self.org.root, *values)

    def audit(self, scope: str, action: str, payload: dict, candidate: int | None = None,
              *, pending_retirement: dict | None = None) -> None:
        with self.db._lock:
            if self.db.in_transaction:
                raise RuntimeError("maintenance needs its own transaction")
            try:
                if candidate is not None:
                    changed = self.db.execute(
                        "UPDATE dream_kb_candidates SET status='promoted',promoted_kb_slug=?,updated_at=? "
                        "WHERE id=? AND status='pending'",
                        (scope, command_time().isoformat(), candidate))
                    if changed.rowcount != 1:
                        raise RuntimeError("candidate drift")
                if pending_retirement is not None:
                    # Settle the original move and its reversal in one transaction.
                    payload["reverses_audit_id"] = self.db.insert_audit_log_uncommitted(
                        task_id="kb:" + scope, agent=pending_retirement["actor_id"],
                        action="kb_retired", payload=pending_retirement)
                    self.check(canonical(payload))
                self.db.insert_audit_log_uncommitted(
                    task_id="kb:" + scope, agent=self.actor, action=action, payload=payload)
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise

    def events(self, slug: str, action: str) -> list[dict]:
        return [r for r in self.db.get_audit_logs("kb:" + slug) if r["action"] == action]

    def parse_entry(self, slug: str, raw: bytes) -> KBEntry:
        entry = self.store._parse(normalize_lines(raw.decode()))
        if entry.slug != slug:
            refuse()
        return entry

    def reversal(self, retirement: dict, retirement_id: int | None) -> dict:
        return dict(v=1, actor_id=self.actor, slug=retirement["slug"], archive_id=retirement["archive_id"],
                    reverses_audit_id=retirement_id, revision_sha256=retirement["before_sha256"])

    def restore(self, aid: str) -> dict:
        data = manifest(self.org, aid)
        slug = data["slug"]
        retirement = {k: data[k] for k in (
            "v", "actor_id", "slug", "reason", "survivor_slug", "archive_id", "run_id", "before_sha256")}
        if (data["v"] != 1 or not isinstance(data["actor_id"], str) or not data["actor_id"]
                or data["reason"] not in ("duplicate", "superseded", "contradicted")
                or not actionable(slug) or not actionable(data["survivor_slug"]) or slug == data["survivor_slug"]
                or not re.fullmatch("[a-f0-9]{64}", data["run_id"])):
            stale()
        retired = [e for e in self.events(slug, "kb_retired") if e["payload"]["archive_id"] == aid]
        if len(retired) > 1 or (retired and retired[0]["payload"] != retirement):
            stale()
        retirement_id = retired[0]["id"] if retired else None
        for event in self.events(slug, "kb_restored"):
            if event["payload"]["archive_id"] == aid:
                receipt = event["payload"]
                if (not retirement_id or receipt["slug"] != slug or receipt["reverses_audit_id"] != retirement_id
                        or receipt["revision_sha256"] != data["before_sha256"]):
                    stale()
                return self.finish_restore(receipt)
        target = self.store.path_for(slug)
        source = self.retired / aid / target.name
        if target.exists() or target.is_symlink():
            refuse("kb_restore_slug_occupied", 409)
        raw = read_bytes(source)
        if sha256(raw).hexdigest() != data["before_sha256"]:
            stale()
        entry = self.parse_entry(slug, raw)
        payload = self.reversal(retirement, retirement_id)
        self.check(raw.decode(), data, payload, canonical(payload))
        if not retired:
            self.check(canonical(retirement))
        self.store.check_proposed(entry)
        self.authorize()
        try:
            os.link(source, target)
        except FileExistsError:
            refuse("kb_restore_slug_occupied", 409)
        try:
            self.audit(slug, "kb_restored", payload, pending_retirement=None if retired else retirement)
        except Exception as exc:
            if target.samefile(source):
                target.unlink()
            if isinstance(exc, SecretError):
                raise
            refuse("kb_maintenance_interrupted", 500, committed=0, stage="restore_audit")
        return self.finish_restore(payload)

    def finish_restore(self, payload: dict) -> dict:
        """Retry only derived work. Never reinstall a historical generation."""
        target = self.store.path_for(payload["slug"])
        source = self.retired / payload["archive_id"] / target.name
        try:
            if source.exists() or source.is_symlink():
                if (sha256(read_bytes(source)).hexdigest() != payload["revision_sha256"]
                        or target.is_symlink() or not target.exists() or not target.samefile(source)):
                    stale()
                self.store.check_proposed()
                self.authorize()
                source.unlink()
            # A failed index write may be the only remaining effect. Compare
            # against today's active files, including any subsequent edits.
            index = self.store.root / "_index.md"
            expected = self.store._index_content(self.store.list_entries()).encode()
            if not index.exists() or read_bytes(index) != expected:
                self.authorize()
                self.store.regenerate_index()
        except OSError:
            refuse("kb_maintenance_interrupted", 500, committed=1, stage="restore_projection")
        return payload

    def imports(self, supplied: dict, active: dict, applying: bool) -> tuple[list, list, int]:
        # Include already promoted members only for a verified interrupted run.
        prior = supplied.get("allocations", []) if applying else []
        ids = [item["id"] for item in prior]
        candidates = self.db.execute(
            "SELECT c.*, d.agent_name AS owner, d.status AS dream_status FROM dream_kb_candidates c "
            "LEFT JOIN dreams d ON d.id=c.dream_id WHERE c.status='pending' "
            "OR c.id IN (SELECT value FROM json_each(?)) ORDER BY c.id", (canonical(ids),)).fetchall()
        submissions = []
        allocations = []
        for item in candidates:
            row = dict(item)
            if row["dream_status"] != "completed" or row["owner"] != row["agent_name"]:
                stale()
            self.check(row)
            entry = KBEntry(row["slug"], row["title"], "precedent", row["topic"], row["body_markdown"])
            submissions.append((entry, row["owner"], row["dream_id"]))
            allocations.append(dict(id=row["id"], dream_id=row["dream_id"], author_id=row["owner"],
                requested_slug=row["slug"], source_sha256=digest({k: v for k, v in row.items()
                    if k not in ("status", "promoted_kb_slug", "updated_at")})))
        prepared = list(self.store.prepare_sequence(submissions))
        committed = 0
        for n, ((write, _), item, row) in enumerate(zip(prepared, allocations, candidates, strict=True)):
            slug = write.entry.slug
            item["slug"] = slug
            if write.reused:
                # Reconstruct the exact writer output using the original installation
                # clock. A body match alone cannot authorize changed metadata.
                entry, owner, did = submissions[n]
                stamp = write.entry.authored_at
                expected = replace(entry, slug=slug, source_task=did, requested_slug=entry.slug,
                                   authored_at=stamp, updated_at=stamp, authored_by=owner, updated_by=owner)
                if not stamp or self.store._serialize(expected).encode() != write.content:
                    stale()
                if applying and slug not in supplied.get("active", {}):
                    active.pop(slug)
            elif row["slug"] in active:
                raw = active[row["slug"]]
                old = self.parse_entry(row["slug"], raw)
                # _parse strips leading blank lines. Remove just the writer's
                # framing and preserve every submitted byte, including CRLF.
                _, framing, stored = raw.partition(b"\n---\n\n")
                body = row["body_markdown"].encode()
                serialized = body if body.endswith(b"\n") else body + b"\n"
                if (old.source_task == row["dream_id"] and old.requested_slug in (None, row["slug"])
                        and framing and stored in (body, serialized)):
                    # Legacy Accept could install before its row update. An
                    # ambiguous prior effect requires explicit reconciliation.
                    stale()
            if row["status"] != "pending":
                if (n != committed or row["status"] != "promoted" or row["promoted_kb_slug"] != slug
                        or not write.reused or not any(e["payload"] == self.publication(item, write)
                                                     for e in self.events(slug, "kb_published"))):
                    stale()
                committed += 1
        return allocations, prepared, committed

    def publication(self, item: dict, write: KBWrite) -> dict:
        return dict(v=1, source="import", actor_id=self.actor, author_id=item["author_id"],
                    requested_slug=item["requested_slug"], slug=item["slug"], dream_id=item["dream_id"],
                    candidate_id=item["id"], revision_sha256=write.digest)

    def recover_moves(self, supplied: dict, run: str, active: dict, archives: dict) -> dict:
        moved = {}
        for action in supplied["actions"]:
            slug = action["slug"]
            if not SLUG_RE.fullmatch(slug):
                refuse()
            aid = archive_id(run, slug)
            if f"{aid}/manifest.json" not in archives:
                continue
            data = manifest(self.org, aid)
            archives.pop(f"{aid}/manifest.json")
            if f"{aid}/{slug}.md" in archives:
                if slug in active:
                    stale()
                active[slug] = read_bytes(self.retired / aid / f"{slug}.md")
                archives.pop(f"{aid}/{slug}.md")
            moved[slug] = data
        return moved

    def plan(self, kind: str, applying: bool, body: dict) -> dict:
        supplied = body.get("plan", {})
        confirmation = body.get("confirmation_ref")
        if (not isinstance(supplied, dict) or set(body) - {"plan", "expect_digest", "confirmation_ref"}
                or confirmation is not None and (not isinstance(confirmation, str) or len(confirmation) > 1024)):
            refuse()
        self.check(body, canonical(body))
        run = digest(supplied)
        if applying:
            if not isinstance(body.get("expect_digest"), str) or not isinstance(supplied.get("actions"), list):
                refuse()
            if body["expect_digest"] != run or supplied.get("org") != self.org.slug:
                stale()
            if any(e["payload"]["plan_digest"] == run for e in self.events("~" + kind, f"kb_{kind}_completed")):
                stale()
        try:
            pointers = promoted(self.org.root)
            active, archives = inventory(self.store)
        except (OSError, ValueError):
            stale()
        moved, allocations, writes, committed = {}, [], [], 0
        if kind == "import":
            allocations, writes, committed = self.imports(supplied, active, applying)
        elif applying:
            moved = self.recover_moves(supplied, run, active, archives)
        revisions = {s: sha256(raw).hexdigest() for s, raw in active.items()}
        if applying and (revisions != supplied.get("active") or archives != supplied.get("archives")
                         or allocations != supplied.get("allocations") or sorted(pointers) != supplied.get("pointers")):
            stale()
        entries = {s: self.parse_entry(s, raw) for s, raw in sorted(active.items())}
        for write, _ in writes:
            entries[write.entry.slug] = write.entry
        analysis = analyze(entries, pointers, command_time().date())
        actions = supplied.get("actions", analysis["proposed"])
        if not isinstance(actions, list):
            refuse()
        validate(actions, entries)
        selected = [a for a in actions if a["slug"] not in analysis["protected"]]
        if kind == "cleanup" and selected:
            # Preflight restore admission against this snapshot. YAML escapes
            # can expose different text in parsed fields and the rebuilt index.
            self.check(self.store._index_content(list(entries.values())))
            for action in selected:
                entry = entries[action["slug"]]
                self.check(active[entry.slug].decode(), entry.slug, entry.title, entry.type,
                           entry.topic, entry.tags, entry.body)
        counts = dict(scanned=len(entries), protected=len(analysis["protected"]),
                      flagged=len(set().union(*analysis["flags"].values())))
        if kind == "import":
            counts.update(publish=len(writes), blocked=0,
                          collisions=sum(a["requested_slug"] != a["slug"] for a in allocations))
        plan = dict(v=1, kind=kind, org=self.org.slug, active=revisions, archives=archives, pointers=sorted(pointers),
                    allocations=allocations, counts=counts, actions=actions, **analysis)
        self.check(plan, canonical(plan))
        if not applying:
            return {"plan": plan, "digest": digest(plan)}
        if digest(plan) != run:
            stale()
        if kind == "cleanup":
            if len(selected) > 30:
                refuse("kb_plan_over_cap")
            remaining = {a["slug"] for a in analysis["proposed"]} - {a["slug"] for a in actions}
            counts.update(retired=len(selected), skipped=len(actions) - len(selected),
                          remaining=len(remaining.difference(analysis["protected"])))
        summary = dict(v=1, actor_id=self.actor, run_id=run, plan_digest=run, counts=counts,
                       confirmation_ref=confirmation)
        self.check(summary, canonical(summary))
        if kind == "import":
            steps = []
            for item, (write, index) in zip(allocations, writes, strict=True):
                payload = self.publication(item, write)
                self.check(payload, canonical(payload))
                steps.append((write, index, payload))
            return self.apply_import(steps, committed, summary)
        return self.cleanup(active, entries, moved, selected, summary)

    def apply_import(self, steps: list, committed: int, summary: dict) -> dict:
        self.authorize()
        stage = "summary"
        try:
            for write, index, payload in steps[committed:]:
                stage = "install"
                self.store.install([write], index)
                stage = "publication_audit"
                self.audit(write.entry.slug, "kb_published", payload, payload["candidate_id"])
                committed += 1
            stage = "summary"
            self.audit("~import", "kb_import_completed", summary)
        except Exception:
            refuse("kb_maintenance_interrupted", 500, committed=committed, stage=stage)
        return summary

    def cleanup(self, active: dict, entries: dict, moved: dict, actions: list, summary: dict) -> dict:
        run = summary["run_id"]
        steps = []
        remaining = dict(entries)
        for action in actions:
            slug = action["slug"]
            aid = archive_id(run, slug)
            payload = dict(v=1, actor_id=self.actor, slug=slug, reason=action["reason"],
                           survivor_slug=action["survivor_slug"], archive_id=aid, run_id=run,
                           before_sha256=sha256(active[slug]).hexdigest())
            manifest = dict(payload, org=self.org.slug, evidence=action.get("evidence"),
                            survivor_sha256=sha256(active[action["survivor_slug"]]).hexdigest())
            if slug in moved and moved[slug] != manifest:
                stale()
            encoded = canonical(dict(manifest, checksum=digest(manifest)))
            folder = self.retired / aid
            # mkdir may have succeeded before the manifest's temporary file
            # could be created. Reuse only that empty, real directory.
            if slug not in moved and children(folder):
                stale()
            archived = folder / f"{slug}.md"
            retirement_id = next((e["id"] for e in self.events(slug, "kb_retired") if e["payload"] == payload), None)
            if retirement_id is not None and not archived.exists():
                stale()
            del remaining[slug]
            index = self.store._index_content(list(remaining.values()))
            self.check(active[slug].decode(), manifest, encoded, index, canonical(payload))
            steps.append((slug, archived, encoded, payload, retirement_id, index))
        # Restoring just one entry can make lines adjacent that never touch
        # in the original index or any intermediate cleanup index.
        for action in actions:
            restored = entries[action["slug"]]
            self.check(self.store._index_content([*remaining.values(), restored]))
        self.authorize()
        # Keep other users of the shared connection from allocating audit IDs
        # between preflight and the per-move commits. A resumed prefix has IDs.
        with self.db._lock:
            last_id = self.db.execute(
                "SELECT COALESCE((SELECT seq FROM sqlite_sequence WHERE name='audit_log'), 0)"
            ).fetchone()[0]
            for _, _, _, payload, retirement_id, _ in steps:
                if retirement_id is None:
                    # If the move is interrupted, restore first admits a null ID.
                    pending = self.reversal(payload, None)
                    self.check(pending, canonical(pending))
                    last_id += 1
                    retirement_id = last_id
                reversal = self.reversal(payload, retirement_id)
                self.check(reversal, canonical(reversal))
            return self.apply_cleanup(steps, moved, summary)

    def apply_cleanup(self, steps: list, moved: dict, summary: dict) -> dict:
        committed = 0
        stage = "summary"
        try:
            for slug, archived, encoded, payload, retirement_id, index in steps:
                if retirement_id is None:
                    stage = "archive"
                    if slug not in moved:
                        self.store._atomic_write(archived.parent / "manifest.json", encoded, create=True)
                    if not archived.exists():
                        self.store.path_for(slug).rename(archived)
                    self.store.install_index(index)
                    stage = "retirement_audit"
                    self.audit(slug, "kb_retired", payload)
                committed += 1
            stage = "summary"
            self.audit("~cleanup", "kb_cleanup_completed", summary)
        except Exception:
            refuse("kb_maintenance_interrupted", 500, stage=stage, committed=committed)
        return dict(summary, archives=[step[3]["archive_id"] for step in steps])
