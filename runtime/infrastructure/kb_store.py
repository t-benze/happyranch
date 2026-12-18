"""File-backed knowledge-base store.

Flat markdown entries under ``<runtime>/kb/``; filename == slug.
YAML frontmatter + body. Daemon owns identity stamping.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

import yaml

from runtime.infrastructure.note_yaml import NoteLoader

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
    requested_slug: str | None = None
    # Read-only historical pointers for the maintenance reference scan.
    related_entries: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class KBWrite:
    entry: KBEntry
    content: bytes
    previous: bytes | None = None
    reused: bool = False

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


@dataclass
class KBSummary:
    slug: str
    title: str
    type: str
    topic: str
    tags: list[str]
    updated_at: Optional[str]
    source_task: str | None = None
    requested_slug: str | None = None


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
        if not SLUG_RE.fullmatch(slug):
            raise InvalidSlug(f"invalid_slug: {slug!r}")

    def _validate_entry_structure(self, entry: KBEntry, *, existing: KBEntry | None = None) -> None:
        for required in ("title", "type", "topic"):
            val = getattr(entry, required, None)
            if not val or not isinstance(val, str):
                raise InvalidEntry("missing_frontmatter", f"missing field: {required}")
        if len(entry.body.encode("utf-8")) > MAX_BODY_BYTES:
            raise InvalidEntry("entry_too_large", f"body exceeds {MAX_BODY_BYTES}B")
        if entry.supersedes is not None:
            target = entry.supersedes
            retained = existing and existing.slug == entry.slug and existing.supersedes == target
            if not SLUG_RE.fullmatch(target) or not (
                self.path_for(target).exists() or (retained and self.reserved(target))
            ):
                raise InvalidEntry("invalid_supersedes", f"unknown slug {entry.supersedes!r}")

    def reserved(self, slug: str) -> bool:
        self.validate_slug(slug)
        return any((self.root / ".retired").glob(f"*/{slug}.md"))

    def prepare(self, entry: KBEntry, agent: str, *, update: bool = False) -> KBWrite:
        admit(self._root.parent, entry.slug, entry.title, entry.type, entry.topic, entry.tags,
              entry.body, entry.supersedes, entry.source_task)
        self.validate_slug(entry.slug)
        target = self.path_for(entry.slug)
        previous = None
        existing = None
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stamped = replace(entry, authored_by=agent, authored_at=now, updated_by=agent, updated_at=now)
        if update:
            if not target.exists():
                raise NotFound(entry.slug)
            previous = target.read_bytes()
            existing = self._parse(previous.decode())
            stamped.authored_by = existing.authored_by
            stamped.authored_at = existing.authored_at
            if existing.source_task == entry.source_task:
                stamped.requested_slug = existing.requested_slug
        self._validate_entry_structure(entry, existing=existing)
        if not update and self.reserved(entry.slug):
            raise SlugExists(entry.slug, "")
        if not update and (target.exists() or target.is_symlink()):
            raise SlugExists(entry.slug, self.read_entry(entry.slug).title)
        rendered = self._serialize(stamped)
        admit(self._root.parent, rendered)
        return KBWrite(stamped, rendered.encode(), previous)

    def prepare_batch(self, entries: list[KBEntry], agent: str, *, dream_id: str | None = None,
                      update: bool = False) -> tuple[list[KBWrite], str]:
        """Caller holds the org writer interval through install. No staging on disk."""
        writes = []
        index = ""
        for write, index in self.prepare_sequence(
            [(entry, agent, dream_id) for entry in entries], update=update,
        ):
            writes.append(write)
        return writes, index

    def prepare_sequence(
        self, submissions: list[tuple[KBEntry, str, str | None]], *, update: bool = False,
    ) -> Iterator[tuple[KBWrite, str]]:
        """Preflight in publication order, sharing allocations across dream owners."""
        if not submissions:
            return
        active = self._summaries_by_path()
        occupied = {p.stem for p in self.root.glob("*.md")} | {"search", "stats", "reindex"}
        occupied.update(p.stem for p in (self.root / ".retired").glob("*/*.md"))
        reusable: dict[tuple[str, str], list[str]] = {}
        for path, summary in active.items():
            # A claimed slug alone cannot identify a prior installation.
            if (isinstance(summary.source_task, str) and isinstance(summary.requested_slug, str)
                    and SLUG_RE.fullmatch(summary.slug) and path == self.path_for(summary.slug)):
                reusable.setdefault((summary.source_task, summary.requested_slug), []).append(summary.slug)
        for entry, agent, dream_id in submissions:
            self.validate_slug(entry.slug)
            write = None
            if dream_id:
                self._validate_entry_structure(entry)
                requested = entry.slug
                for target in reusable.get((dream_id, requested), []):
                    self.validate_slug(target)
                    raw = self.path_for(target).read_bytes()
                    body = entry.body if entry.body.endswith("\n") else entry.body + "\n"
                    if raw.partition(b"\n---\n\n")[2] == body.encode():
                        admit(self._root.parent, target, raw.decode())
                        existing = self._parse(raw.decode())
                        if (existing.slug, existing.source_task, existing.requested_slug) == (target, dream_id, requested):
                            write = KBWrite(existing, raw, reused=True)
                            break
                if write is None:
                    slug = requested
                    number = 2
                    while slug in occupied:
                        suffix = f"-{number}"
                        slug = requested[:64 - len(suffix)] + suffix
                        number += 1
                    entry = replace(entry, slug=slug, requested_slug=requested, source_task=dream_id)
            write = write or self.prepare(entry, agent, update=update)
            item = write.entry
            occupied.add(item.slug)
            # Retain historical files even when their header claims this slug.
            active[self.path_for(item.slug)] = KBSummary(
                item.slug, item.title, item.type, item.topic, item.tags, item.updated_at,
                item.source_task, item.requested_slug)
            index = self._index_content([active[p] for p in sorted(active)])
            admit(self._root.parent, index)
            yield write, index

    def install(self, writes: list[KBWrite], index: str) -> None:
        if not writes:
            return
        installed = []
        try:
            for write in writes:
                if not write.reused:
                    path = self.path_for(write.entry.slug)
                    self._atomic_write(path, write.content.decode(), create=write.previous is None)
                    installed.append(write)
        except Exception:
            self.undo(installed)
            raise
        self.install_index(index)

    def install_index(self, index: str) -> None:
        try:
            self._atomic_write(self.root / "_index.md", index)
        except Exception:  # the admitted index is a repairable projection
            logging.getLogger(__name__).warning("KB index write failed. Run kb reindex.")

    def undo(self, writes: list[KBWrite]) -> None:
        for write in reversed(writes):
            path = self.path_for(write.entry.slug)
            try:
                if not write.reused and not path.is_symlink() and path.read_bytes() == write.content:
                    if write.previous is None:
                        path.unlink()
                    else:
                        self._atomic_write(path, write.previous.decode())
            except OSError:
                logging.getLogger(__name__).warning("Incomplete KB install could not be rolled back")

    @command_scope()
    def write_entry(self, entry: KBEntry, agent: str) -> KBEntry:
        write = self.prepare(entry, agent)
        self.check_proposed(write.entry)
        self._atomic_write(self.path_for(entry.slug), write.content.decode(), create=True)
        return write.entry

    def _existing_path(self, slug: str) -> Path:
        # The old $ anchor also admitted one final LF. Only look up that
        # exact filename, never a normalized slug or a new write target.
        if not SLUG_RE.match(slug):
            raise InvalidSlug(f"invalid_slug: {slug!r}")
        path = self.path_for(slug)
        if slug.endswith("\n") and path.is_symlink():
            raise NotFound(slug)
        if not path.is_file():
            raise NotFound(slug)
        return path

    def read_entry(self, slug: str) -> KBEntry:
        return self._parse(self._existing_path(slug).read_text())

    def list_entries(
        self, topic: Optional[str] = None, type: Optional[str] = None  # noqa: A002
    ) -> list[KBSummary]:
        return [item for item in self._summaries_by_path().values()
                if (topic is None or item.topic == topic) and (type is None or item.type == type)]

    def _scan_entries(self) -> Iterator[tuple[Path, KBEntry]]:
        """Only project usable rows. Direct reads and edits still parse the target."""
        for path in sorted(self._root.glob("*.md")):
            if path.name == "_index.md":
                continue
            try:
                entry = self._parse(path.read_text())
            except InvalidEntry:
                continue
            if all(isinstance(value, str) for value in (entry.slug, entry.title, entry.type, entry.topic)):
                yield path, entry

    def _summaries_by_path(self) -> dict[Path, KBSummary]:
        out = {}
        for path, entry in self._scan_entries():
            out[path] = KBSummary(
                slug=entry.slug,
                title=entry.title,
                type=entry.type,
                topic=entry.topic,
                tags=entry.tags,
                updated_at=entry.updated_at,
                source_task=entry.source_task,
                requested_slug=entry.requested_slug,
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
        for _, entry in self._scan_entries():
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
        for _, entry in self._scan_entries():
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
        write = self.prepare(entry, agent, update=True)
        self.check_proposed(write.entry)
        self._atomic_write(self.path_for(entry.slug), write.content.decode())
        return write.entry

    @command_scope()
    def delete_entry(self, slug: str) -> None:
        path = self._existing_path(slug)
        self.check_proposed(remove=slug)
        path.unlink()

    def search(self, query: str, limit: int = 20) -> list[KBSearchHit]:
        q = query.lower().strip()
        if not q:
            return []
        hits: list[KBSearchHit] = []
        for _, entry in self._scan_entries():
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

    def _index_content(self, summaries: list[KBSummary] | list[KBEntry]) -> str:
        groups: dict[str, list[KBSummary | KBEntry]] = {}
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
            "requested_slug",
            "supersedes",
        ):
            val = getattr(entry, key)
            if val is not None:
                fm[key] = val
        fm_text = yaml.safe_dump(fm, sort_keys=False).strip()
        body = entry.body if entry.body.endswith("\n") else entry.body + "\n"
        return f"---\n{fm_text}\n---\n\n{body}"

    def _parse(self, text: str) -> KBEntry:
        if not text.startswith("---"):
            raise InvalidEntry("missing_frontmatter", "no leading frontmatter")
        # A legal slug or a title can itself contain three dashes.
        parts = re.split(r"(?m)^---[ \t]*\r?$", text, maxsplit=2)
        if len(parts) < 3:
            raise InvalidEntry("missing_frontmatter", "malformed frontmatter")
        try:
            fm = yaml.load(parts[1], Loader=NoteLoader) or {}
        except Exception as exc:
            # SafeLoader constructors can also raise e.g. ValueError for an impossible date.
            raise InvalidEntry("missing_frontmatter", "malformed KB header") from exc
        if not isinstance(fm, dict):
            raise InvalidEntry("missing_frontmatter", "expected a KB mapping")
        body = parts[2].lstrip("\n")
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
            requested_slug=fm.get("requested_slug"),
            related_entries=fm.get("related_entries") or [],
            supersedes=fm.get("supersedes"),
            authored_by=fm.get("authored_by"),
            authored_at=fm.get("authored_at"),
            updated_by=fm.get("updated_by"),
            updated_at=fm.get("updated_at"),
            body=body,
        )

    def _atomic_write(self, target: Path, content: str, *, create: bool = False) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            prefix=target.stem + ".", suffix=".tmp", dir=str(target.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
            if create:
                # Link a complete file without replacing even a concurrent external create.
                os.link(tmp_path, target)
                try:
                    os.unlink(tmp_path)
                except OSError:
                    logging.getLogger(__name__).warning("KB temporary link cleanup failed")
            else:
                os.replace(tmp_path, target)
        except Exception:
            try:
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass
            raise
