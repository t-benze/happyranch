"""Digest-bound KB maintenance under the org DB and KB writer gates."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from typing import NoReturn

from fastapi import HTTPException

from runtime.daemon.org_state import OrgState
from runtime.infrastructure.kb_inventory import (
    actionable, analyze, canonical, digest, fingerprint, inventory, normalize_lines, promoted,
)
from runtime.infrastructure.kb_store import KBEntry, KBStore, KBWrite
from runtime.org_secrets.content import admit, command_time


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


class Maintenance:
    def __init__(self, org: OrgState, authorize: Callable[[], str]) -> None:
        self.org = org
        self.db = org.db
        self.authorize = authorize
        self.actor = authorize()
        self.store = KBStore(org.root / "kb")

    def check(self, *values: object) -> None:
        admit(self.org.root, *values)

    def audit(self, scope: str, action: str, payload: dict, candidate: int | None = None) -> None:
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

    def plan(self, kind: str, applying: bool, body: dict) -> dict:
        if applying and kind != "import":
            refuse()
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
            if any(e["payload"]["plan_digest"] == run for e in self.events("~import", "kb_import_completed")):
                stale()
        try:
            pointers = promoted(self.org.root)
            active, archives = inventory(self.store)
        except (OSError, ValueError):
            stale()
        allocations, writes, committed = [], [], 0
        if kind == "import":
            allocations, writes, committed = self.imports(supplied, active, applying)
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
            # Validate selected content during preview. YAML escapes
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
        summary = dict(v=1, actor_id=self.actor, run_id=run, plan_digest=run, counts=counts,
                       confirmation_ref=confirmation)
        self.check(summary, canonical(summary))
        steps = []
        for item, (write, index) in zip(allocations, writes, strict=True):
            payload = self.publication(item, write)
            self.check(payload, canonical(payload))
            steps.append((write, index, payload))
        return self.apply_import(steps, committed, summary)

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
