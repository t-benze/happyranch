"""File-backed knowledge-base store.

Flat markdown entries under ``<runtime>/kb/``; filename == slug.
YAML frontmatter + body. Daemon owns identity stamping.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

import yaml

from runtime.infrastructure.note_yaml import NoteLoader, split_note_header

from runtime.org_secrets.content import admit, command_scope


SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_BODY_BYTES = 32 * 1024


class InvalidSlug(ValueError):
    pass


class InvalidEntry(ValueError):
    """Raised for any structural validation failure other than slug.

    ``code`` encodes which §6 table row triggered: ``missing_frontmatter``,
    ``entry_too_large``, ``invalid_supersedes``.
    """

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class SlugExists(ValueError):
    def __init__(self, slug: str, existing_title: str) -> None:
        self.slug = slug
        self.existing_title = existing_title
        super().__init__(f"slug_exists: {slug}")


class NotFound(LookupError):
    pass


@dataclass
class KBEntry:
    slug: str
    title: str
    type: str
    topic: str
    body: str
    tags: list[str] = field(default_factory=list)
    source_task: Optional[str] = None
    supersedes: Optional[str] = None
    authored_by: Optional[str] = None
    authored_at: Optional[str] = None
    updated_by: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class KBSummary:
    slug: str
    title: str
    type: str
    topic: str
    tags: list[str]
    updated_at: Optional[str]


@dataclass
class KBDuplicate:
    slug: str
    title: str
    similarity: float


@dataclass
class KBSearchHit:
    slug: str
    title: str
    snippet: str
    score: int  # higher = better


class KBStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, slug: str) -> Path:
        return self._root / f"{slug}.md"

    def validate_slug(self, slug: str) -> None:
        if not SLUG_RE.match(slug):
            raise InvalidSlug(f"invalid_slug: {slug!r}")

    def _validate_entry_structure(self, entry: KBEntry) -> None:
        for required in ("title", "type", "topic"):
            val = getattr(entry, required, None)
            if not val or not isinstance(val, str):
                raise InvalidEntry("missing_frontmatter", f"missing field: {required}")
        if len(entry.body.encode("utf-8")) > MAX_BODY_BYTES:
            raise InvalidEntry("entry_too_large", f"body exceeds {MAX_BODY_BYTES}B")
        if entry.supersedes is not None:
            if not SLUG_RE.match(entry.supersedes) or not self.path_for(entry.supersedes).exists():
                raise InvalidEntry("invalid_supersedes", f"unknown slug {entry.supersedes!r}")

    @command_scope()
    def write_entry(self, entry: KBEntry, agent: str) -> KBEntry:
        admit(self._root.parent, entry.slug, entry.title, entry.type, entry.topic, entry.tags, entry.body)
        self.validate_slug(entry.slug)
        self._validate_entry_structure(entry)
        target = self.path_for(entry.slug)
        if target.exists():
            existing = self.read_entry(entry.slug)
            raise SlugExists(entry.slug, existing.title)
        self.check_proposed(entry)
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stamped = KBEntry(**{**entry.__dict__})
        stamped.authored_by = agent
        stamped.authored_at = now
        stamped.updated_by = agent
        stamped.updated_at = now
        self._atomic_write(target, self._serialize(stamped))
        return stamped

    def read_entry(self, slug: str) -> KBEntry:
        self.validate_slug(slug)
        path = self.path_for(slug)
        if not path.exists():
            raise NotFound(slug)
        return self._parse(path.read_text())

    def list_entries(
        self, topic: Optional[str] = None, type: Optional[str] = None  # noqa: A002
    ) -> list[KBSummary]:
        return [item for item in self._summaries_by_path().values()
                if (topic is None or item.topic == topic) and (type is None or item.type == type)]

    def _summaries_by_path(self) -> dict[Path, KBSummary]:
        out = {}
        for path in sorted(self._root.glob("*.md")):
            if path.name == "_index.md":
                continue
            try:
                entry = self._parse(path.read_text())
            except InvalidEntry:
                continue
            out[path] = KBSummary(
                slug=entry.slug,
                title=entry.title,
                type=entry.type,
                topic=entry.topic,
                tags=entry.tags,
                updated_at=entry.updated_at,
            )
        return out

    def _parse_authored_at(self, raw: Optional[str]) -> Optional[datetime]:
        """Compare instants in UTC, treating dates and naive times as UTC."""
        if not isinstance(raw, str):
            return None
        try:
            stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            return stamp.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            return None

    def count_entries_created_since(self, since: datetime) -> int:
        """Count KB entries whose ``authored_at`` is >= ``since``.

        Used by the dashboard summary aggregation. Reads the same filesystem
        state as :meth:`list_entries` — no separate index. Entries with a
        missing or unparseable ``authored_at`` are skipped.
        """
        n = 0
        for path in sorted(self._root.glob("*.md")):
            if path.name == "_index.md":
                continue
            try:
                entry = self._parse(path.read_text())
            except InvalidEntry:
                continue
            authored = self._parse_authored_at(entry.authored_at)
            if authored is not None and authored >= since:
                n += 1
        return n

    def list_entries_created_since(self, since: datetime) -> list[dict]:
        """List entries authored on or after ``since``, newest first.

        Returns a list of dicts with keys ``slug``, ``title``, ``type``, and
        ``created_at`` (sourced from ``KBEntry.authored_at`` — the field is
        renamed at the dict boundary to match dashboard consumer
        expectations without altering the underlying schema). Entries with a
        missing or unparseable ``authored_at`` are skipped.
        """
        out: list[tuple[datetime, dict]] = []
        for path in sorted(self._root.glob("*.md")):
            if path.name == "_index.md":
                continue
            try:
                entry = self._parse(path.read_text())
            except InvalidEntry:
                continue
            authored = self._parse_authored_at(entry.authored_at)
            if authored is None or authored < since:
                continue
            out.append((authored, {
                "slug": entry.slug,
                "title": entry.title,
                "type": entry.type,
                "created_at": entry.authored_at,
            }))
        out.sort(key=lambda pair: pair[0], reverse=True)
        return [row for _, row in out]

    def find_near_duplicates(
        self, title: str, tags: list[str], threshold: float = 0.7, min_tag_overlap: int = 2
    ) -> list[KBDuplicate]:
        tag_set = set(tags)
        out: list[KBDuplicate] = []
        norm_title = title.lower().strip()
        for summary in self.list_entries():
            sim = SequenceMatcher(None, norm_title, summary.title.lower().strip()).ratio()
            overlap = len(tag_set & set(summary.tags))
            if sim >= threshold or overlap >= min_tag_overlap:
                out.append(KBDuplicate(
                    slug=summary.slug, title=summary.title, similarity=round(sim, 3)
                ))
        out.sort(key=lambda c: c.similarity, reverse=True)
        return out

    @command_scope()
    def update_entry(self, entry: KBEntry, agent: str) -> KBEntry:
        self.check_proposed(entry)
        self.validate_slug(entry.slug)
        self._validate_entry_structure(entry)
        target = self.path_for(entry.slug)
        if not target.exists():
            raise NotFound(entry.slug)
        existing = self._parse(target.read_text())
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stamped = KBEntry(**{**entry.__dict__})
        stamped.authored_by = existing.authored_by
        stamped.authored_at = existing.authored_at
        stamped.updated_by = agent
        stamped.updated_at = now
        self._atomic_write(target, self._serialize(stamped))
        return stamped

    @command_scope()
    def delete_entry(self, slug: str) -> None:
        self.validate_slug(slug)
        path = self.path_for(slug)
        if not path.exists():
            raise NotFound(slug)
        self.check_proposed(remove=slug)
        path.unlink()

    def search(self, query: str, limit: int = 20) -> list[KBSearchHit]:
        q = query.lower().strip()
        if not q:
            return []
        hits: list[KBSearchHit] = []
        for path in sorted(self._root.glob("*.md")):
            if path.name == "_index.md":
                continue
            try:
                entry = self._parse(path.read_text())
            except InvalidEntry:
                continue
            score = 0
            snippet = ""
            if q in entry.title.lower():
                score = 10
                snippet = entry.title
            elif q in entry.body.lower():
                score = 5
                snippet = self._snippet(entry.body, q)
            elif any(q in t.lower() for t in entry.tags) or q in entry.topic.lower():
                score = 2
                snippet = f"topic={entry.topic} tags={entry.tags}"
            if score > 0:
                hits.append(KBSearchHit(
                    slug=entry.slug, title=entry.title, snippet=snippet, score=score
                ))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    @staticmethod
    def _snippet(body: str, q: str, width: int = 80) -> str:
        idx = body.lower().find(q)
        if idx < 0:
            return body[:width]
        start = max(0, idx - width // 2)
        end = min(len(body), idx + width // 2)
        return body[start:end].replace("\n", " ")

    @command_scope()
    def regenerate_index(self) -> None:
        self.check_proposed()
        self._atomic_write(self._root / '_index.md', self._index_content(self.list_entries()))

    def _index_content(self, summaries: list[KBSummary]) -> str:
        groups: dict[str, list[KBSummary]] = {}
        for s in summaries:
            groups.setdefault(s.topic, []).append(s)
        for topic in groups:
            groups[topic].sort(key=lambda s: s.slug)
        lines = ["# Knowledge Base Index", ""]
        for topic in sorted(groups.keys()):
            lines.append(f"## {topic}")
            lines.append("")
            for s in groups[topic]:
                lines.append(f"- `{s.slug}` — {s.title}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def check_proposed(self, entry: KBEntry | None = None, *, remove: str | None = None) -> None:
        """Preflight the complete proposed entry and newly published index.

        Run before an entry write/delete too: discovering a secret in a retained
        index title after that first mutation would leave a partial command.
        """
        # Historical frontmatter slugs need not match their filenames.
        summaries = self._summaries_by_path()
        if remove is not None:
            summaries.pop(self.path_for(remove), None)
        if entry is not None:
            admit(self._root.parent, entry.slug, entry.title, entry.type, entry.topic, entry.tags, entry.body)
            summaries[self.path_for(entry.slug)] = KBSummary(
                entry.slug, entry.title, entry.type, entry.topic, entry.tags, entry.updated_at)
        admit(self._root.parent, self._index_content([summaries[p] for p in sorted(summaries)]))

    def _serialize(self, entry: KBEntry) -> str:
        fm: dict = {
            "slug": entry.slug,
            "title": entry.title,
            "type": entry.type,
            "topic": entry.topic,
        }
        if entry.tags:
            fm["tags"] = entry.tags
        for key in (
            "authored_by",
            "authored_at",
            "updated_by",
            "updated_at",
            "source_task",
            "supersedes",
        ):
            val = getattr(entry, key)
            if val is not None:
                fm[key] = val
        fm_text = yaml.safe_dump(fm, sort_keys=False).strip()
        body = entry.body if entry.body.endswith("\n") else entry.body + "\n"
        return f"---\n{fm_text}\n---\n\n{body}"

    def _parse(self, text: str) -> KBEntry:
        try:
            header, body = split_note_header(text)
        except ValueError as exc:
            raise InvalidEntry("missing_frontmatter", str(exc)) from exc
        fm = yaml.load(header, Loader=NoteLoader) or {}
        raw_tags = fm.get("tags")
        # The writer and API contract produce a list of strings. Some older
        # hand-authored frontmatter uses a scalar instead; it denotes one tag,
        # not an iterable of characters. Unsupported YAML shapes remain an
        # empty tag set so list/search projections stay safe for malformed
        # historical documents.
        if isinstance(raw_tags, str):
            tags = [raw_tags] if raw_tags else []
        elif isinstance(raw_tags, list) and all(isinstance(tag, str) for tag in raw_tags):
            tags = raw_tags
        else:
            tags = []
        return KBEntry(
            slug=fm.get("slug", ""),
            title=fm.get("title", ""),
            type=fm.get("type", ""),
            topic=fm.get("topic", ""),
            tags=tags,
            source_task=fm.get("source_task"),
            supersedes=fm.get("supersedes"),
            authored_by=fm.get("authored_by"),
            authored_at=fm.get("authored_at"),
            updated_by=fm.get("updated_by"),
            updated_at=fm.get("updated_at"),
            body=body,
        )

    def _atomic_write(self, target: Path, content: str) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            prefix=target.stem + ".", suffix=".tmp", dir=str(target.parent)
        )
        try:
            with os.fdopen(fd, "w") as f:
                f.write(content)
            os.replace(tmp_path, target)
        except Exception:
            try:
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass
            raise
