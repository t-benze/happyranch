"""File-backed per-agent learnings store.

Per-entry markdown under ``<workspace>/learnings/``; filename is
``<id>-<slug>.md``. Mirrors the shape of ``kb_store.py`` one level down.
"""
from __future__ import annotations

from runtime.org_secrets.content import admit, command_scope, command_time

import logging
import os
import re
import tempfile
from collections import Counter
from collections.abc import Collection
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Optional

import yaml

from runtime.infrastructure.note_yaml import NoteLoader


@dataclass(frozen=True)
class MemoryDigestRender:
    """Text and item exposure captured by one memory render pass.

    IDs come only from appended item blocks, never text extraction. Empty
    item lists can accompany a header/nudge-only render; that is not exposure.
    """

    text: str | None
    pointer_ids: tuple[str, ...] = ()
    full_body_ids: tuple[str, ...] = ()

    @property
    def digest_ids(self) -> tuple[str, ...]:
        """Rendered item order: full blocks first, then pointer lines."""
        return self.full_body_ids + self.pointer_ids


# THR-032 Phase R (thorough rename): ids move LRN-NNN -> MEM-NNN. New items
# allocate the canonical MEM- prefix; the legacy LRN- prefix stays a permanent,
# never-removed resolution alias (§3.3, §7.2(b)) so any old LRN- reference —
# un-rewritten body ref, historical artifact, KB source_task, founder typing a
# remembered id — resolves forever. ID_RE accepts both; the two prefixes are
# aliases of the same opaque number.
CANONICAL_ID_PREFIX = "MEM"
LEGACY_ID_PREFIX = "LRN"
_ID_PREFIXES = (CANONICAL_ID_PREFIX, LEGACY_ID_PREFIX)
ID_RE = re.compile(r"^(?:LRN|MEM)-\d{3,}$")
_ID_PARTS_RE = re.compile(r"^(LRN|MEM)-(\d{3,})$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_BODY_BYTES = 32 * 1024
NOTE_PARSE_ERRORS = (ValueError, TypeError, AttributeError, OverflowError, yaml.YAMLError)


def _check_record_utf8(record: dict) -> None:
    """YAML escapes can produce surrogates even when the source was valid UTF-8."""
    pending: list[object] = [record]
    seen = set()
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            value.encode("utf-8")
        elif isinstance(value, (dict, list, tuple, set)) and id(value) not in seen:
            seen.add(id(value))  # YAML aliases can share or revisit a container.
            pending.extend(value)
            if isinstance(value, dict):
                pending.extend(value.values())


def _normalize_time_fields(record: dict, *keys: str) -> None:
    """Project only permitted dream timestamps, preserving quoted text and nulls."""
    for key in keys:
        value = record.get(key)
        if isinstance(value, date):
            record[key] = value.isoformat()


def _compaction_timestamp(value: object) -> datetime | None:
    """Read ISO strings or YAML dates as UTC; naive values mean UTC."""
    if isinstance(value, date):
        value = value.isoformat()
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _id_variants(id: str) -> list[str]:
    """Return the id and its prefix-swapped alias (the permanent LRN-/MEM-
    resolution shim). For a non-id string, return it unchanged. The id as
    given comes first so a same-prefix file is preferred when both exist."""
    m = _ID_PARTS_RE.match(id)
    if not m:
        return [id]
    prefix, num = m.group(1), m.group(2)
    other = CANONICAL_ID_PREFIX if prefix == LEGACY_ID_PREFIX else LEGACY_ID_PREFIX
    return [id, f"{other}-{num}"]

# THR-032 Phase 1 (harness-agnostic memory layer): additive frontmatter enums.
PROVENANCE_VALUES = {"experiential", "reflective", "directive", "inherited"}
SCOPE_VALUES = {"agent", "team", "org"}
LIFECYCLE_VALUES = {"valid", "superseded", "evicted"}


def _clamp_salience(value: object) -> int:
    """Clamp salience into [0, 100]; both reads and writes normalize."""
    return max(0, min(100, int(value)))


class InvalidLearningId(ValueError):
    pass


class InvalidLearningEntry(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class _MissingFrontmatter(InvalidLearningEntry):
    """Legacy non-records may be skipped even by strict reference scans."""


class _UnreadableHistory(InvalidLearningEntry):
    """A historical collection has keys that cannot safely be projected as links."""


class LearningIdExists(ValueError):
    def __init__(self, id: str) -> None:
        self.id = id
        super().__init__(f"id_exists: {id}")


class LearningSlugExists(ValueError):
    def __init__(self, slug: str) -> None:
        self.slug = slug
        super().__init__(f"slug_exists: {slug}")


class LearningNotFound(LookupError):
    pass


class PromotedLocked(ValueError):
    def __init__(self, id: str, kb_slug: str) -> None:
        self.id = id
        self.kb_slug = kb_slug
        super().__init__(f"promoted_locked: {id} -> {kb_slug}")


@dataclass
class LearningSummary:
    id: str
    slug: str
    title: str
    topic: str
    tags: list[str]
    promoted_to: Optional[str]
    updated_at: Optional[str]
    lifecycle: str
    provenance: str
    salience: int
    inherited_from: dict | None = None
    imported_at: str | None = None


@dataclass
class LearningSearchHit:
    id: str
    slug: str
    title: str
    snippet: str
    score: int
    # THR-032 P4a: additive fields for improved search ranking
    source: str = "memory"
    lifecycle: str = "valid"
    provenance: str = "experiential"
    salience: int = 50
    updated_at: str | None = None
    inherited_from: dict | None = None
    imported_at: str | None = None


@dataclass
class MemoryCompactionPolicy:
    """Policy knobs for memory compaction (THR-032 P3b)."""
    salience_floor: int = 10
    stale_days: int = 45
    superseded_grace_days: int = 7
    max_evictions_per_run: int = 25


@dataclass
class MemoryCompactionCandidate:
    id: str
    title: str
    reason: str
    current_lifecycle: str


@dataclass
class MemoryCompactionResult:
    dry_run: bool
    candidates: list[MemoryCompactionCandidate] = field(default_factory=list)
    evicted: list[str] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # Only persisted rechecks supply audit provenance. Selection can contain duplicate IDs.
    evicted_from: dict[str, str] = field(default_factory=dict)


@dataclass
class MemoryItem:
    id: str
    slug: str
    title: str
    topic: str
    body: str
    tags: list[str] = field(default_factory=list)
    source_task: Optional[str] = None
    related_to: list[str] = field(default_factory=list)
    supersedes: Optional[str] = None
    promoted_to: Optional[str] = None
    authored_by: Optional[str] = None
    authored_at: Optional[str] = None
    updated_by: Optional[str] = None
    updated_at: Optional[str] = None
    # THR-032 Phase 1 additive frontmatter (defaults reproduce pre-rename behavior).
    provenance: str = "experiential"
    scope: str = "agent"
    lifecycle: str = "valid"
    salience: int = 50
    # THR-091: optional last-verified timestamp (ISO-8601). None = never verified.
    last_verified: str | None = None
    inherited_from: dict | None = None
    imported_at: str | None = None
    content_updated_at: str | None = None
    # Legacy files omitted valid. Keep that storage default for existing consumers.
    lifecycle_recorded: bool = False

    @property
    def read_status(self) -> str:
        if self.promoted_to:
            return "promoted pointer"
        if self.lifecycle_recorded and isinstance(self.lifecycle, str) and self.lifecycle in LIFECYCLE_VALUES:
            return self.lifecycle
        return "unknown"

    def edit_summary(self) -> dict:
        edited = _compaction_timestamp(self.content_updated_at)
        verified = _compaction_timestamp(self.last_verified)
        return {
            "content_updated_at": self.content_updated_at,
            "edited_days_ago": max(0, (datetime.now(timezone.utc) - edited).days) if edited else None,
            "verification_historical": verified < edited if verified and edited else None,
        }

    def age_summary(self, now: datetime | None = None) -> dict:
        """Compute entry age + optional last_verified age for display.

        Returns a dict with ``age_days`` (now - updated_at) and,
        ONLY when ``last_verified`` is set, ``last_verified_age_days``.
        """
        if now is None:
            now = datetime.now(timezone.utc)

        def _days_since(ts: str | None) -> int | None:
            dt = _compaction_timestamp(ts)
            return max(0, (now - dt).days) if dt else None

        result: dict = {"age_days": _days_since(self.updated_at)}
        if self.last_verified:
            lv_days = _days_since(self.last_verified)
            if lv_days is not None:
                result["last_verified_age_days"] = lv_days
        return result


class _RetainedMemoryItem(MemoryItem):
    """Read-only historical projection. Keep its references, never rewrite it."""


def _indexable(topic: object, tags: Collection[object], origin: object) -> bool:
    return (isinstance(topic, str) and all(isinstance(tag, str) for tag in tags)
            and (origin is None or (isinstance(origin, dict) and _INDEX_ORIGIN_KEYS.issubset(origin))))


_INDEX_ORIGIN_KEYS = {"source_id", "archive_id", "archive_version", "archive_item_id"}
_IndexReads = dict[Path, tuple[str, MemoryItem]]


def _lrn_numeric_suffix(s: "LearningSummary") -> int:
    """Extract the integer suffix of an LRN-NNN id for numeric ordering.

    String sort breaks at LRN-1000+ ('LRN-999' > 'LRN-1000' lexicographically).
    Keep permissively read historical IDs in the index, after valid IDs.
    """
    if not isinstance(s.id, str) or ID_RE.fullmatch(s.id) is None:
        return -1
    return int(s.id.split("-", 1)[1])


class _CompactionReferences:
    """Run-local non-evicted reference sources, including self references."""

    def __init__(self) -> None:
        self.entries: dict[Path, MemoryItem] = {}
        self.references: Counter[str] = Counter()
        self.supersedes: Counter[str] = Counter()
        self.contributions: dict[Path, tuple[set[str], set[str]]] = {}

    def replace(self, path: Path, entry: MemoryItem) -> None:
        self.discard(path)
        refs: set[str] = set()
        supersedes: set[str] = set()
        if entry.lifecycle != "evicted":
            refs.update(ref for ref in entry.related_to if isinstance(ref, str))
            refs.update(re.findall(r"\b(?:MEM|LRN)-\d{3,}\b", entry.body))
            if isinstance(entry.supersedes, str):
                supersedes.add(entry.supersedes)
        self.references.update(refs)
        self.supersedes.update(supersedes)
        self.entries[path] = entry
        self.contributions[path] = refs, supersedes

    def discard(self, path: Path) -> None:
        old_refs, old_supersedes = self.contributions.pop(path, (set(), set()))
        self.references.subtract(old_refs)
        self.supersedes.subtract(old_supersedes)
        self.entries.pop(path, None)

    def is_referenced(self, entry_id: str, *, ignore_supersedes: bool) -> bool:
        variants = _id_variants(entry_id)
        if any(self.references[v] > 0 or (not ignore_supersedes and self.supersedes[v] > 0)
               for v in variants):
            return True
        # The permissive reader also accepts historical non-ID strings. Keep
        # their original literal body matching without reparsing entry files.
        if ID_RE.fullmatch(entry_id) is None:
            return any(re.search(rf"\b{re.escape(v)}\b", entry.body)
                       for entry in self.entries.values() if entry.lifecycle != "evicted"
                       for v in variants)
        return False


class MemoryStore:
    def __init__(
        self, root: Path, compaction_config: "MemoryCompactionConfig | None" = None,
        *, on_auto_compaction: Callable[[MemoryCompactionResult], None] | None = None,
        for_dream: bool = False,
    ) -> None:
        self._root = root
        self._for_dream = for_dream
        self._compaction_config: "MemoryCompactionConfig | None" = compaction_config
        self._on_auto_compaction = on_auto_compaction

    @property
    def root(self) -> Path:
        return self._root

    @staticmethod
    def validate_id(id: str) -> None:
        if not ID_RE.match(id):
            raise InvalidLearningId(f"invalid_id: {id!r}")

    @staticmethod
    def validate_slug(slug: str) -> None:
        if not SLUG_RE.match(slug):
            raise InvalidLearningEntry("invalid_slug", f"slug {slug!r} fails regex")

    _ID_FILE_RE = re.compile(r"^(?:LRN|MEM)-(\d{3,})-")

    def _entry_paths(self) -> list["Path"]:
        """All entry files under either prefix, numeric-suffix ordered.

        Globbing both MEM-*.md and LRN-*.md lets a store hold a mix of migrated
        (MEM-) and not-yet-migrated (LRN-) files and still list/search/index
        them all — the permanent resolution shim at the directory level."""
        paths = [
            p
            for prefix in _ID_PREFIXES
            for p in self._root.glob(f"{prefix}-*.md")
            if p.name != "_index.md"
        ]

        return sorted(paths, key=self._path_order)

    def _path_order(self, path: Path) -> tuple[int, bool, str]:
        # Keep MEM before LRN for equal numbers, then break ties by filename.
        return self._path_number(path), path.name.startswith("LRN-"), path.name

    def _path_number(self, path: Path) -> int:
        match = self._ID_FILE_RE.match(path.name)
        return int(match.group(1)) if match else 0

    def _validate_entry_structure(self, entry: MemoryItem) -> None:
        # Required fields (excluding id, which is server-allocated on add)
        for required in ("slug", "title", "topic"):
            val = getattr(entry, required, None)
            if not val or not isinstance(val, str):
                raise InvalidLearningEntry(
                    "missing_frontmatter", f"missing field: {required}"
                )
        # Slug shape
        if not SLUG_RE.match(entry.slug):
            raise InvalidLearningEntry(
                "invalid_slug", f"slug {entry.slug!r} fails regex"
            )
        # Body size
        if len(entry.body.encode("utf-8")) > MAX_BODY_BYTES:
            raise InvalidLearningEntry(
                "entry_too_large", f"body exceeds {MAX_BODY_BYTES}B"
            )
        # THR-032 additive fields: enum-validate the three enums; clamp salience
        # (clamp, never reject) so the stored value is always in [0, 100].
        if entry.provenance not in PROVENANCE_VALUES:
            raise InvalidLearningEntry(
                "invalid_provenance", f"provenance {entry.provenance!r} not allowed"
            )
        if entry.scope not in SCOPE_VALUES:
            raise InvalidLearningEntry(
                "invalid_scope", f"scope {entry.scope!r} not allowed"
            )
        if entry.lifecycle not in LIFECYCLE_VALUES:
            raise InvalidLearningEntry(
                "invalid_lifecycle", f"lifecycle {entry.lifecycle!r} not allowed"
            )
        entry.salience = _clamp_salience(entry.salience)
        if entry.provenance == "inherited":
            block = entry.inherited_from
            if (not isinstance(block, dict) or set(block) != {
                "archive_id", "archive_version", "archive_item_id", "source_id", "source_dates",
            } or any(not isinstance(block.get(k), str) or not block[k].strip()
                     for k in ("archive_id", "archive_item_id", "source_id"))
                    or type(block.get("archive_version")) is not int or block["archive_version"] < 1
                    or not isinstance(block.get("source_dates"), list) or not block["source_dates"]
                    or not isinstance(entry.imported_at, str) or not entry.imported_at):
                raise InvalidLearningEntry("invalid_inherited_from", "inherited attribution required")
            for dates in block["source_dates"]:
                if (not isinstance(dates, dict) or set(dates) != {"reference_id", "authored_at", "observed_at"}
                        or not isinstance(dates["reference_id"], str) or not dates["reference_id"]
                        or any(dates[k] is not None and not isinstance(dates[k], str)
                               for k in ("authored_at", "observed_at"))):
                    raise InvalidLearningEntry("invalid_inherited_from", "source dates required; null means unknown")
        elif entry.inherited_from is not None or entry.imported_at is not None:
            raise InvalidLearningEntry("invalid_inherited_from", "inherited provenance required")

    @command_scope()
    def write_inherited_entry(self, entry: MemoryItem, expected_content: str) -> MemoryItem:
        """Write a durably reserved Instill intent, exclusively, without compaction.

        The knowledge owner supplies fixed import timestamps and holds admission
        and allocation locks. No ordinary write/supersede/compaction path runs.
        A failed write may have created bytes: the owner must retain uncertainty.
        """
        self.check_proposed(entry)
        self.validate_id(entry.id)
        self._validate_entry_structure(entry)
        if (entry.provenance != "inherited" or entry.supersedes is not None
                or entry.related_to or entry.promoted_to is not None or entry.lifecycle != "valid"
                or not entry.authored_by or not entry.authored_at
                or self._serialize(entry) != expected_content):
            raise InvalidLearningEntry("invalid_inherited_intent", "exact additive intent required")
        if self._find_by_id(entry.id) is not None:
            raise LearningIdExists(entry.id)
        if self._find_by_slug(entry.slug) is not None:
            raise LearningSlugExists(entry.slug)
        target = self.path_for(entry.id, entry.slug)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(expected_content)
            stream.flush()
            os.fsync(stream.fileno())
        directory_fd = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        return entry

    def next_id(self) -> str:
        # Continue the single per-agent number line across BOTH prefixes so the
        # first post-rename id is MEM-<max+1> (e.g. MEM-074 follows LRN-073) —
        # never a reset to 1 (§3.3).
        max_n = 0
        for path in self._entry_paths():
            m = self._ID_FILE_RE.match(path.name)
            if m:
                n = int(m.group(1))
                if n > max_n:
                    max_n = n
        return f"{CANONICAL_ID_PREFIX}-{max_n + 1:03d}"

    def path_for(self, id: str, slug: str) -> Path:
        return self._root / f"{id}-{slug}.md"

    def _find_by_id(self, id: str, *, destinations: Collection[Path] | None = None) -> Optional[Path]:
        # Permanent shim: try the id as given, then its prefix-swapped alias,
        # so `read LRN-061` resolves a migrated MEM-061 file forever (§7.2(b)).
        for variant in _id_variants(id):
            paths = (self._root.glob(f"{variant}-*.md") if destinations is None else
                     (p for p in destinations if p.name.startswith(variant + "-")))
            first = min(paths, key=self._path_order, default=None)
            if first is not None:
                return first
        return None

    def _replacement_path(self, path: Path, existing: MemoryItem, slug: str) -> Path:
        if slug == existing.slug:
            return path
        # A historical frontmatter ID can be a date or belong to a sibling.
        # Preserve the filename ID (including an actual legacy prefix).
        prefix, number, _ = path.name.split("-", 2)
        return self.path_for(f"{prefix}-{number}", slug)

    def _find_by_slug(
        self, slug: str, *, exact: bool = False, destinations: Collection[Path] | None = None,
    ) -> Optional[Path]:
        for prefix in _ID_PREFIXES:
            pattern = f"{prefix}-*-{slug}.md"
            paths = (self._root.glob(pattern) if destinations is None
                     else (path for path in destinations if path.match(pattern)))
            for path in paths:
                if exact:
                    match = self._ID_FILE_RE.match(path.name)
                    if not match or path.stem[match.end():] != slug:
                        continue
                return path
        return None

    def _validate_cross_refs(self, entry: MemoryItem) -> None:
        for ref in entry.related_to:
            if ref == entry.id:
                raise InvalidLearningEntry(
                    "self_reference", f"related_to cannot reference self: {ref!r}",
                )
            if not ID_RE.match(ref) or self._find_by_id(ref) is None:
                raise InvalidLearningEntry(
                    "unknown_related_id", f"related_to references unknown id: {ref!r}",
                )
        if entry.supersedes is not None:
            if entry.supersedes == entry.id:
                raise InvalidLearningEntry(
                    "self_reference", f"supersedes cannot reference self: {entry.supersedes!r}",
                )
            path = self._find_by_id(entry.supersedes) if ID_RE.match(entry.supersedes) else None
            if path is None:
                raise InvalidLearningEntry(
                    "unknown_supersedes", f"supersedes references unknown id: {entry.supersedes!r}",
                )
            # Only explicit add/update supersession rewrites the predecessor.
            predecessor = self._parse_target(path.read_text())
            if not isinstance(predecessor.lifecycle, str) or predecessor.lifecycle not in LIFECYCLE_VALUES:
                raise InvalidLearningEntry("invalid_lifecycle", "Invalid predecessor lifecycle")

    @command_scope()
    def write_entry(self, entry: MemoryItem, agent: str) -> MemoryItem:
        self.check_proposed(entry)
        self.validate_id(entry.id)
        self._validate_entry_structure(entry)
        self._validate_cross_refs(entry)
        if self._find_by_id(entry.id) is not None:
            raise LearningIdExists(entry.id)
        if self._find_by_slug(entry.slug) is not None:
            raise LearningSlugExists(entry.slug)
        now = command_time().strftime("%Y-%m-%dT%H:%M:%SZ")
        stamped = MemoryItem(**{**entry.__dict__})
        stamped.authored_by = agent
        stamped.authored_at = now
        stamped.updated_by = agent
        stamped.updated_at = now
        stamped.content_updated_at = now
        stamped.lifecycle_recorded = True
        target = self.path_for(stamped.id, stamped.slug)
        self._atomic_write(target, self._serialize(stamped))
        # THR-032 P3b: when a new entry supersedes an existing one, mark the
        # predecessor `superseded` under the same serialized write. This closes
        # the gap where `supersedes` exists but the predecessor can still appear
        # `valid`. Existing historical supersedes do not need a migration.
        _superseded_prior = None
        if entry.supersedes is not None:
            _superseded_prior = self._mark_superseded_by(entry.supersedes, stamped.id, agent)
        # Store on the stamped item for route handler audit
        stamped._superseded_target_id = entry.supersedes if _superseded_prior else None

        # THR-091 WS-D: auto-trigger compaction after successful write.
        # Inline check — no new route/OpenAPI/TaskStatus needed.
        if (
            self._compaction_config is not None
            and self._compaction_config.enabled
            and self._compaction_config.auto_trigger_entry_count > 0
        ):
            # The entry is already published. Optional retirement must not
            # prevent callers from completing the add and its audit.
            try:
                entry_count = len(self._entry_paths())
                if entry_count >= self._compaction_config.auto_trigger_entry_count:
                    cc = self._compaction_config
                    policy = MemoryCompactionPolicy(
                        salience_floor=cc.salience_floor,
                        stale_days=cc.stale_days,
                        superseded_grace_days=cc.superseded_grace_days,
                        max_evictions_per_run=cc.max_evictions_per_run,
                    )
                    self.compact(dry_run=False, policy=policy,
                                 on_eviction=self._on_auto_compaction)
            except Exception:
                logging.getLogger(__name__).warning("Automatic memory compaction or audit failed after memory write")

        return stamped

    @command_scope()
    def update_entry(
        self, id: str, entry: MemoryItem, agent: str,
        *, salience: int | None = None, explicit_fields: Collection[str] = (),
    ) -> MemoryItem:
        self.validate_id(id)
        existing_path = self._find_by_id(id)
        if existing_path is None:
            raise LearningNotFound(id)
        existing = self._parse_target(existing_path.read_text())
        if existing.promoted_to is not None:
            raise PromotedLocked(id, existing.promoted_to)
        # Canonicalize the WRITE id to the resolved item's own on-disk id.
        # The LRN-/MEM- shim accepts a legacy id at the resolve boundary (`id`
        # may be LRN-061), but a migrated item must stay canonical MEM forever:
        # updating via the LRN- alias must NOT rewrite MEM-061 back to LRN-061
        # (§3.3/§7.2(b)). existing.id is the parsed canonical id, so this is
        # pure id-normalization — never a prefix flip.
        entry.id = existing.id
        entry.promoted_to = existing.promoted_to  # always None at this point
        # Content edits preserve metadata; salience changes are explicit.
        entry.lifecycle = existing.lifecycle
        entry.salience = existing.salience if salience is None else _clamp_salience(salience)
        entry.provenance = existing.provenance
        entry.scope = existing.scope
        entry.last_verified = existing.last_verified
        entry.inherited_from = deepcopy(existing.inherited_from)
        entry.imported_at = existing.imported_at
        if entry.source_task is None and "source_task" not in explicit_fields:
            entry.source_task = existing.source_task
        self.check_proposed(entry, replacing=existing_path)
        self._validate_entry_structure(entry)
        self._validate_cross_refs(entry)
        # Reject slug collision with a DIFFERENT entry
        if entry.slug != existing.slug:
            if self._find_by_slug(entry.slug) is not None:
                raise LearningSlugExists(entry.slug)
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stamped = MemoryItem(**{**entry.__dict__})
        # Carry an omitted link only on the saved copy. Its predecessor may
        # be missing or restored and needs neither validation nor retirement.
        if entry.supersedes is None and "supersedes" not in explicit_fields:
            stamped.supersedes = existing.supersedes
        stamped.authored_by = existing.authored_by
        stamped.authored_at = existing.authored_at
        stamped.updated_by = agent
        stamped.updated_at = now
        stamped.content_updated_at = now
        stamped.lifecycle_recorded = True
        target = self._replacement_path(existing_path, existing, stamped.slug)
        self._atomic_write(target, self._serialize(stamped))
        # Remove the old file if slug changed
        if existing_path != target and existing_path.exists():
            existing_path.unlink()
        # THR-032 P3b: supersede marking on update
        _superseded_prior = None
        if entry.supersedes is not None:
            _superseded_prior = self._mark_superseded_by(entry.supersedes, stamped.id, agent)
        stamped._superseded_target_id = entry.supersedes if _superseded_prior else None
        return stamped

    def _entry_path(self, id_or_slug: str) -> Path:
        path = (
            self._find_by_id(id_or_slug) if ID_RE.match(id_or_slug)
            else self._find_by_slug(id_or_slug, exact=True)
        )
        if path is None:
            raise LearningNotFound(id_or_slug)
        return path

    def read_revision(self, path: Path) -> tuple[MemoryItem, str]:
        return self.parse_revision(path.read_bytes())

    def parse_revision(self, raw: bytes) -> tuple[MemoryItem, str]:
        """Parse and hash one snapshot, preserving line endings in the hash."""
        import hashlib
        return self._parse_target(raw.decode("utf-8").replace("\r\n", "\n")), hashlib.sha256(raw).hexdigest()

    def read_entry(self, id_or_slug: str) -> MemoryItem:
        return self._parse(self._entry_path(id_or_slug).read_text())

    def read_with_replacement(self, id_or_slug: str) -> tuple[MemoryItem, str]:
        path = self._entry_path(id_or_slug)
        entry = self._parse(path.read_text())
        return entry, self.current_replacement(entry.id, path)

    def current_replacement(
        self, entry_id: str, start_path: Path, *, proposed_successor: str | None = None,
    ) -> str:
        """Follow incoming supersedes edges only, treating LRN and MEM as aliases."""
        if not isinstance(entry_id, str) or not ID_RE.fullmatch(entry_id):
            return "ambiguous"
        successors: dict[str, list[tuple[str, str, Path]]] = {}
        unique_paths: dict[str, Path | None] = {}
        for path in self._entry_paths():
            # A stale copy from a rename may have no supersedes field.
            match = self._ID_FILE_RE.match(path.name)
            if match:
                number = match.group(1)
                unique_paths[number] = None if number in unique_paths else path
            try:
                text = path.read_text()
                if "supersedes" not in text:
                    continue
                item = self._parse(text)
            except (OSError, ValueError):
                # An incomplete graph cannot establish uniqueness.
                return "ambiguous"
            if isinstance(item.supersedes, str) and ID_RE.fullmatch(item.supersedes):
                successors.setdefault(item.supersedes[4:], []).append((item.id, item.read_status, path))

        if unique_paths.get(entry_id[4:]) != start_path:
            return "ambiguous"
        if proposed_successor is not None:
            # Preview the valid edge update_entry would write. Walk both
            # branches together so even a cycle via inactive notes is visible.
            successor_path = unique_paths.get(proposed_successor[4:])
            if successor_path is None:
                return "ambiguous"
            successors.setdefault(entry_id[4:], []).append((proposed_successor, "valid", successor_path))
        pending = [entry_id[4:]]
        seen = set(pending)
        current = None
        while pending:
            for mid, status, path in successors.get(pending.pop(), ()):
                if not isinstance(mid, str) or not ID_RE.fullmatch(mid) or mid[4:] in seen:
                    return "ambiguous"
                if unique_paths.get(mid[4:]) != path:
                    return "ambiguous"
                seen.add(mid[4:])
                if status == "valid":
                    if current is not None:
                        return "ambiguous"
                    current = mid
                pending.append(mid[4:])
        return current or "none found"

    def _serialize(self, entry: MemoryItem) -> str:
        fm: dict = {
            "id": entry.id,
            "slug": entry.slug,
            "title": entry.title,
            "topic": entry.topic,
        }
        if entry.tags:
            fm["tags"] = entry.tags
        for key in (
            "authored_by", "authored_at", "updated_by", "updated_at",
            "source_task", "supersedes", "promoted_to", "content_updated_at",
        ):
            val = getattr(entry, key)
            if val is not None:
                fm[key] = val
        if entry.related_to:
            fm["related_to"] = entry.related_to
        # Preserve default omissions on legacy round trips. Ordinary writes
        # and restores explicitly record valid for direct reads.
        if entry.provenance != "experiential":
            fm["provenance"] = entry.provenance
        if entry.scope != "agent":
            fm["scope"] = entry.scope
        if entry.lifecycle_recorded or entry.lifecycle != "valid":
            fm["lifecycle"] = entry.lifecycle
        if entry.salience != 50:
            fm["salience"] = entry.salience
        # THR-091: omit last_verified when None (byte-identical round-trip)
        if entry.last_verified is not None:
            fm["last_verified"] = entry.last_verified
        if entry.inherited_from is not None:
            fm["inherited_from"] = entry.inherited_from
            fm["imported_at"] = entry.imported_at
        fm_text = yaml.safe_dump(fm, sort_keys=False).strip()
        body = entry.body if entry.body.endswith("\n") else entry.body + "\n"
        return f"---\n{fm_text}\n---\n\n{body}"

    def _parse_target(self, text: str) -> MemoryItem:
        item = self._parse(text)
        if isinstance(item, _RetainedMemoryItem):
            raise InvalidLearningEntry("invalid_metadata", "Cannot rewrite malformed memory metadata")
        return item

    def _parse(self, text: str, *, for_retrieval: bool = False) -> MemoryItem:
        # SafeLoader constructors (including explicit scalar tags) can raise
        # arbitrary exceptions. Limit this boundary to in-memory decoding.
        try:
            item = self._parse_record(text, for_retrieval=for_retrieval)
            _check_record_utf8(vars(item))
            return item
        except InvalidLearningEntry:
            raise
        except Exception as exc:
            raise InvalidLearningEntry("invalid_metadata", "Malformed memory record") from exc

    def _parse_record(self, text: str, *, for_retrieval: bool) -> MemoryItem:
        if not text.startswith("---"):
            raise _MissingFrontmatter("missing_frontmatter", "no leading frontmatter")
        # Inline dashes belong to YAML values. Later delimiter lines belong to the body.
        parts = re.split(r"(?m)^---$", text, maxsplit=2)
        if len(parts) < 3 or parts[0]:
            raise _MissingFrontmatter("missing_frontmatter", "malformed frontmatter")
        body = parts[2].lstrip("\n")
        # Validate the two memory collections before timestamp construction.
        # Strict dream metadata must still see native timestamps in text fields.
        legacy = {}
        native = not self._for_dream and self._root.name == "memory"
        loader = (yaml.SafeLoader if self._for_dream else NoteLoader)(parts[1])
        try:
            root = loader.get_single_node()
            if isinstance(root, yaml.MappingNode):
                loader.flatten_mapping(root)
                # SafeLoader puts merged defaults first. Only the last value
                # for each key survives construction. Legacy null means [].
                collections = {key.value: value for key, value in root.value
                               if key.value in ("tags", "related_to")}
                for name, node in collections.items():
                    if node.tag in ("tag:yaml.org,2002:seq", "tag:yaml.org,2002:null"):
                        continue
                    # Search and digest require list-shaped tags, but a legacy
                    # link must not hide an otherwise readable directive.
                    if not native or (for_retrieval and name == "tags"):
                        raise InvalidLearningEntry("invalid_metadata", f"{name} must be a list")
                    if isinstance(node, yaml.ScalarNode) and node.tag != "tag:yaml.org,2002:timestamp":
                        # Keep one complete label or link, even for YAML spellings like off.
                        legacy[name] = [node.value] if node.value else []
                        continue
                    if isinstance(node, yaml.MappingNode):
                        loader.flatten_mapping(node)
                        pairs = node.value
                    elif isinstance(node, yaml.SequenceNode):
                        # SafeLoader constructs !!omap and !!pairs from a sequence
                        # of one-key mappings. Keep the keys as read-only links.
                        pairs = [pair for mapping in node.value for pair in mapping.value]
                    else:
                        raise InvalidLearningEntry("invalid_metadata", f"{name} must be a list")
                    keys = []
                    for key, _ in pairs:
                        if not isinstance(key, yaml.ScalarNode):
                            raise _UnreadableHistory("invalid_metadata", f"Non-scalar key in {name}")
                        # Preserve spellings like off and normalize timestamp keys.
                        keys.append(loader.construct_object(key) if key.tag == "tag:yaml.org,2002:timestamp"
                                    else key.value)
                    legacy[name] = list(dict.fromkeys(keys))
            fm = (loader.construct_document(root) or {}) if root is not None else {}
        finally:
            loader.dispose()
        if legacy:
            fm.update(legacy)
        tags = list(fm.get("tags") or [])
        retained = bool(legacy) or (native and (
            not isinstance(fm.get("id", ""), str)
            or not _indexable(fm.get("topic", ""), tags, fm.get("inherited_from"))))
        item_type = _RetainedMemoryItem if retained else MemoryItem
        item = item_type(
            id=fm.get("id", ""),
            slug=fm.get("slug", ""),
            title=fm.get("title", ""),
            topic=fm.get("topic", ""),
            tags=tags,
            source_task=fm.get("source_task"),
            related_to=list(fm.get("related_to") or []),
            supersedes=fm.get("supersedes"),
            promoted_to=fm.get("promoted_to"),
            authored_by=fm.get("authored_by"),
            authored_at=fm.get("authored_at"),
            updated_by=fm.get("updated_by"),
            updated_at=fm.get("updated_at"),
            content_updated_at=fm.get("content_updated_at"),
            provenance=fm.get("provenance", "experiential"),
            inherited_from=fm.get("inherited_from"),
            imported_at=fm.get("imported_at"),
            scope=fm.get("scope", "agent"),
            lifecycle=fm.get("lifecycle", "valid"),
            lifecycle_recorded="lifecycle" in fm,
            salience=_clamp_salience(fm.get("salience", 50)),
            last_verified=fm.get("last_verified"),
            body=body,
        )
        if for_retrieval:
            # Validate element types before scoring or sorting across records.
            fields = (item.title, item.topic, item.provenance, item.lifecycle, item.scope, *item.tags)
            if (not all(isinstance(value, str) for value in fields)
                    or (item.updated_at is not None and not isinstance(item.updated_at, (str, date)))):
                raise InvalidLearningEntry("invalid_metadata", "Unusable memory retrieval metadata")
        if self._for_dream:
            fields = (item.id, item.slug, item.title, item.topic, item.lifecycle, item.provenance,
                      item.scope, *item.tags, *item.related_to)
            if not all(isinstance(value, str) for value in fields):
                raise InvalidLearningEntry("invalid_metadata", "Malformed memory metadata")
            origin = item.inherited_from
            if origin is not None:
                if not isinstance(origin, dict) or not _INDEX_ORIGIN_KEYS.issubset(origin):
                    raise InvalidLearningEntry("invalid_inherited_from", "Incomplete index attribution")
                sources = origin.get("source_dates")
                if isinstance(sources, list):
                    for source in sources:
                        if isinstance(source, dict):
                            _normalize_time_fields(source, "authored_at", "observed_at")
            _normalize_time_fields(vars(item), "authored_at", "updated_at", "content_updated_at",
                                   "imported_at", "last_verified")
        return item

    def _read_index_entry(
        self, path: Path, *, for_listing: bool = False, reads: _IndexReads | None = None,
    ) -> MemoryItem | None:
        """Use the same retained records for index admission and publication."""
        try:
            text = path.read_text(encoding="utf-8")
            # Always verify the current parser input. Retrieval has stricter
            # metadata checks and must never reuse a write-mode parse.
            if reads is None or for_listing:
                return self._parse(text, for_retrieval=for_listing)
            prior = reads.get(path)
            if prior is not None and prior[0] == text:
                return prior[1]
            item = self._parse(text)
            reads[path] = (text, item)
            return item
        except (_MissingFrontmatter, _UnreadableHistory):
            if self._for_dream and self._root.name == "learnings":
                raise  # Migration must rewrite every source.
        except (FileNotFoundError, ValueError):
            # Ordinary writes use check_batch before publication. Only a
            # read-only listing or a native dream index can omit bad history.
            if not (for_listing or (self._for_dream and self._root.name == "memory")):
                raise
        return None

    def list_entries(
        self,
        topic: Optional[str] = None,
        tag: Optional[str] = None,
        promoted: Optional[bool] = None,
        *,
        for_bootstrap: bool = False,
        for_write: bool = False,
        _index_reads: _IndexReads | None = None,
    ) -> list[LearningSummary]:
        out: list[LearningSummary] = []
        for path in self._entry_paths():
            entry = self._read_index_entry(path, for_listing=not for_write, reads=_index_reads)
            if entry is None:
                continue
            if for_bootstrap and not (isinstance(entry.topic, str) and isinstance(entry.title, str)):
                continue
            if topic is not None and entry.topic != topic:
                continue
            if tag is not None and tag not in entry.tags:
                continue
            if promoted is True and entry.promoted_to is None:
                continue
            if promoted is False and entry.promoted_to is not None:
                continue
            out.append(LearningSummary(
                id=entry.id,
                slug=entry.slug,
                title=entry.title,
                topic=entry.topic,
                tags=entry.tags,
                promoted_to=entry.promoted_to,
                updated_at=entry.updated_at,
                lifecycle=entry.lifecycle,
                provenance=entry.provenance,
                salience=entry.salience,
                inherited_from=entry.inherited_from,
                imported_at=entry.imported_at,
            ))
        return out

    def search(
        self, query: str, limit: int = 20, include_promoted: bool = False,
    ) -> list[LearningSearchHit]:
        q = query.lower().strip()
        if not q:
            return []
        hits: list[LearningSearchHit] = []
        for path in self._entry_paths():
            entry = self._read_index_entry(path, for_listing=True)
            if entry is None:
                continue
            if entry.promoted_to is not None and not include_promoted:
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
                hits.append(LearningSearchHit(
                    id=entry.id, slug=entry.slug, title=entry.title,
                    snippet=snippet, score=score,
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
    def promote(self, id: str, kb_slug: str, agent: str) -> MemoryItem:
        self.validate_id(id)
        if not kb_slug:
            raise InvalidLearningEntry("kb_slug_missing", "kb_slug required")
        existing_path = self._find_by_id(id)
        if existing_path is None:
            raise LearningNotFound(id)
        existing = self._parse_target(existing_path.read_text())
        if existing.promoted_to is not None and existing.promoted_to != kb_slug:
            raise PromotedLocked(id, existing.promoted_to)
        if existing.promoted_to == kb_slug:
            return existing  # truly idempotent: no file write, no timestamp churn
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stub_body = (
            f"See KB precedent: `{kb_slug}`.\n\n"
            f"_Promoted from local learning {id} on {now}._\n"
        )
        stamped = MemoryItem(**{**existing.__dict__})
        stamped.promoted_to = kb_slug
        stamped.body = stub_body
        stamped.updated_by = agent
        stamped.updated_at = now
        self.check_proposed(stamped, replacing=existing_path)
        self._atomic_write(existing_path, self._serialize(stamped))
        return stamped

    def _content(self, *content: object) -> None:
        admit(self._root.parents[2], *content)

    def check_proposed(self, entry: MemoryItem | None = None, *, replacing: Path | None = None) -> None:
        self.check_batch([] if entry is None else [entry], sequential_writes=False, replacing=replacing)

    def _check_index(self, entries: dict[Path, MemoryItem]) -> None:
        # A rename or a fresh recheck can change insertion order. Match the
        # persisted listing even for rows with identical frontmatter IDs.
        items = (entries[path] for path in sorted(entries, key=self._path_order))
        summaries = [LearningSummary(**{key: getattr(item, key)
                     for key in LearningSummary.__dataclass_fields__})
                     for item in items if item.lifecycle != "evicted"]
        rendered = self._index_content(summaries)
        rendered.encode("utf-8")
        self._content(rendered)

    @command_scope()
    def check_batch(
        self, entries: list[MemoryItem], *, sequential_writes: bool = True,
        agent: str | None = None, _index_reads: _IndexReads | None = None, replacing: Path | None = None,
    ) -> bool:
        """Admit sequential writes and indexes. Return whether all reference sources were read."""
        # Index rows belong to files. A retained LRN alias can have the same
        # frontmatter ID as its MEM sibling without being the edited file.
        current: dict[Path, MemoryItem] = {}
        paths = self._entry_paths()
        complete = True
        for path in paths:
            item = self._read_index_entry(path, reads=_index_reads)
            if item is None:
                complete = False
                continue
            if sequential_writes and self._root.name == 'learnings':
                from runtime.infrastructure.memory_migration import _rewrite_entry_file
                rewritten, name = _rewrite_entry_file(self, path.read_text())
                path = self._root / name
                item = self._parse(rewritten)
            current[path] = item
        if sequential_writes and self._root.name == "learnings":
            current = dict(sorted(current.items(), key=lambda pair: self._path_order(pair[0])))
            # Reflection IDs are allocated after migration in the write path.
            first = max((self._path_number(p) for p in current), default=0) + 1
            entries = [MemoryItem(**{**item.__dict__, "id": f"MEM-{first + offset:03d}"})
                       for offset, item in enumerate(entries)]
        now = command_time()
        stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")

        def check_compaction() -> None:
            if self._for_dream and not complete:
                return  # Omitted history can hide references protecting other notes.
            cfg = self._compaction_config
            if not (sequential_writes and cfg is not None and cfg.enabled
                    and cfg.auto_trigger_entry_count > 0 and len(current) >= cfg.auto_trigger_entry_count):
                return
            policy = MemoryCompactionPolicy(salience_floor=cfg.salience_floor, stale_days=cfg.stale_days,
                superseded_grace_days=cfg.superseded_grace_days, max_evictions_per_run=cfg.max_evictions_per_run)
            refs = _CompactionReferences()
            for path, item in current.items():
                refs.replace(path, item)
            selected = []
            for path, item in current.items():
                candidate = self._compact_candidate(item, policy, now, references=refs)
                if candidate is not None:
                    selected.append((candidate, path))
            selected = selected[:policy.max_evictions_per_run]
            self._content([current[path].__dict__ for _, path in selected])
            self._plan_evictions(selected, refs, policy, now, [], [], preview=True)
            current.update(refs.entries)
            self._check_index(current)

        if not entries:
            self._check_index(current)
        for offset, entry in enumerate(entries):
            # An earlier sweep can create an evicted copy at a new filename.
            # That path still reserves its suffix for the next writer.
            if (offset and sequential_writes and self._for_dream and SLUG_RE.match(entry.slug)
                    and self._find_by_slug(entry.slug, destinations=current)):
                raise LearningSlugExists(entry.slug)
            self._content({key: value for key, value in entry.__dict__.items()
                           if key not in {'id', 'source_task', 'related_to', 'supersedes'}})
            if entry.supersedes is not None:
                try:
                    # Admit predecessor content even for a carried link on restore or promotion.
                    predecessor = self.read_entry(entry.supersedes)
                except LearningNotFound as exc:
                    raise InvalidLearningEntry(
                        "unknown_supersedes", f"supersedes references unknown id: {entry.supersedes!r}",
                    ) from exc
                self._content(predecessor.__dict__)
            item = deepcopy(entry)
            target = self.path_for(item.id, item.slug)
            if replacing is not None and replacing in current:
                target = self._replacement_path(replacing, current[replacing], item.slug)
                if target != replacing:
                    del current[replacing]
            current[target] = item
            self._check_index(current)
            # write_entry stamps before compaction; simulate those metadata
            # fields without writing files, changing candidates or auditing.
            item.authored_by = item.updated_by = agent if agent is not None else entry.authored_by
            item.authored_at = item.updated_at = stamp
            if item.provenance != "inherited":  # write_inherited_entry never triggers a sweep.
                check_compaction()
        return complete

    @command_scope()
    def regenerate_index(self) -> None:
        # Start fresh after all writes. Only this publication can reuse the
        # records parsed during its own admission pass.
        reads: _IndexReads = {}
        self.check_batch([], sequential_writes=False, _index_reads=reads)
        summaries = [s for s in self.list_entries(for_write=True, _index_reads=reads)
                     if s.lifecycle != "evicted"]
        self._atomic_write(self._root / '_index.md', self._index_content(summaries))

    def _index_content(self, summaries: list[LearningSummary]) -> str:
        groups: dict[str, list[LearningSummary]] = {}
        for s in summaries:
            # Filter only the rendered row. Both admission and publication
            # still need this file in the compaction reference graph.
            if not _indexable(s.topic, s.tags, s.inherited_from):
                if self._root.name == "learnings":
                    raise InvalidLearningEntry("invalid_metadata", "Cannot migrate unusable index fields")
                continue
            groups.setdefault(s.topic, []).append(s)
        for topic in groups:
            groups[topic].sort(key=_lrn_numeric_suffix, reverse=True)  # newest first
        now = command_time().strftime("%Y-%m-%dT%H:%M:%SZ")
        total = sum(len(v) for v in groups.values())
        lines = [
            f"# Memory Index",
            "",
            f"_Generated {now} — {total} entries_",
            "",
        ]
        for topic in sorted(groups.keys()):
            count = len(groups[topic])
            lines.append(f"## {topic} ({count})")
            lines.append("")
            for s in groups[topic]:
                tags_part = f"  [tags: {', '.join(s.tags)}]" if s.tags else ""
                promo_part = f" ↗ promoted: {s.promoted_to}" if s.promoted_to else ""
                lines.append(
                    f"- `{s.id}` — {s.title}{tags_part}{promo_part}"
                    f"  ({s.provenance}, salience {s.salience})"
                )
                if s.inherited_from is not None:
                    origin = s.inherited_from
                    lines.append(f"  Inherited from `{origin['source_id']}`; archive `{origin['archive_id']}` "
                                 f"v{origin['archive_version']} item `{origin['archive_item_id']}`; imported {s.imported_at}.")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    # ── THR-032 Phase 2: PUSH memory digest (mechanism A) ──

    # Age constants also serve compaction; digest ranking does not use salience.
    _AGE_DECAY_PER_DAY = 2         # lose 2 salience points per day
    _AGE_DECAY_CAP = 30             # max age penalty
    _DEFAULT_BUDGET = 1500

    _ALLOWED_TRANSITIONS: dict[str, set[str]] = {
        "valid": {"superseded", "evicted"},
        "superseded": {"evicted", "valid"},
        "evicted": {"valid"},
    }

    _DIGEST_HEADER = "=== MEMORY-DIGEST (system) ==="
    _DIGEST_INTRO = (
        "Before deciding, read up to 2 relevant memories: "
        "`happyranch memory get <id>`."
    )
    _DIGEST_NUDGE = (
        'Missing recall? `happyranch memory search "<terms>"`.'
    )
    _DIGEST_LINE_FMT = "- `{id}` — {title}  ({provenance})"

    # Digest-only English function words: task boilerplate is not relevance.
    # Search keeps its existing terms, including its short-query fallback.
    _DIGEST_STOP_WORDS = frozenset({
        "a", "an", "and", "are", "as", "at", "be", "been", "but", "by",
        "for", "from", "has", "have", "in", "is", "it", "its", "of", "on",
        "or", "that", "the", "their", "this", "to", "was", "were", "will",
        "with", "you", "your",
    })

    @staticmethod
    def _digest_updated_at(entry: MemoryItem) -> datetime:
        """Compare actual UTC instants; missing/invalid dates sort last."""
        if isinstance(entry.updated_at, str):
            try:
                updated = datetime.fromisoformat(entry.updated_at.replace("Z", "+00:00"))
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=timezone.utc)
                return updated.astimezone(timezone.utc)
            except (ValueError, OverflowError):
                pass
        return datetime.min.replace(tzinfo=timezone.utc)

    def build_memory_digest(
        self,
        brief: str,
        *,
        budget: int | None = None,
        ancestor_task_ids: set[str] | None = None,
        scope: str = "agent",
    ) -> str | None:
        """Compatible text-only API for the single structured render pass."""
        return self.render_memory_digest(
            brief, budget=budget, ancestor_task_ids=ancestor_task_ids, scope=scope,
        ).text

    def render_memory_digest(
        self,
        brief: str,
        *,
        budget: int | None = None,
        ancestor_task_ids: set[str] | None = None,
        scope: str = "agent",
    ) -> MemoryDigestRender:
        """Build a task-relevant, budgeted push digest.

        Returns the ``=== MEMORY-DIGEST (system) ===`` text with exact item
        exposure from this pass. Text is ``None`` when no candidate memories
        exist or the budget is too small to fit any valid digest content.

        Candidate set: ``lifecycle == valid`` AND ``promoted_to is None``.
        Ranking within each rendering group: search term score descending,
        then updated_at newest first, title and ID for deterministic ties.
        Digest-only stop words are removed after the shared search tokenizer.
        Zero-match entries fill remaining space by recency. Salience and lineage
        do not affect ranking; ancestor_task_ids remains an API-compatible input.
        Budget: char-capped (default ~1500); includes header + nudge when
                the candidate set overflows. For budgets too small to fit
                even the header + intro, returns None cleanly.
        In-scope directives (``provenance == 'directive' AND scope == scope``)
        render as FULL BODY blocks FIRST, before pointer lines. When a
        directive's full body doesn't fit the remaining budget, it falls
        back to a normal pointer line (no body truncation, no silent drop).
        All other entries (experiential, reflective, out-of-scope directives)
        remain pointer-only: id, title, provenance.
        Exposure captures only string IDs satisfying ID_RE.fullmatch at actual
        append sites. Permissively parsed malformed IDs keep their rendered text
        but contribute no identity; writer metadata validation remains strict.
        Read-only: no files are written, no mtimes/timestamps are churned.

        Founder-ratified: THR-091 seq7.
        """
        if budget is None:
            budget = self._DEFAULT_BUDGET

        terms = self._search_terms(
            brief.lower().strip() if brief else "", stop_words=self._DIGEST_STOP_WORDS,
        )

        candidates: list[tuple[int, datetime, MemoryItem]] = []
        # (term score, updated_at instant, MemoryItem) for sorting

        for path in self._entry_paths():
            entry = self._read_index_entry(path, for_listing=True)
            if entry is None:
                continue
            # Exclusion filters
            if entry.lifecycle != "valid":
                continue
            if entry.promoted_to is not None:
                continue

            score = self._term_match_score(entry, terms)
            candidates.append((score, self._digest_updated_at(entry), entry))

        if not candidates:
            return MemoryDigestRender(None)

        # Stable sorts from least to most significant: relevance always wins.
        candidates.sort(key=lambda c: (c[2].title, str(c[2].id)))
        candidates.sort(key=lambda c: c[1], reverse=True)
        candidates.sort(key=lambda c: c[0], reverse=True)

        # Fixed header block — always emitted first when any output is produced.
        header = f"{self._DIGEST_HEADER}\n{self._DIGEST_INTRO}\n\n"
        header_len = len(header)

        # If budget can't even fit the header, return None cleanly.
        if budget < header_len:
            return MemoryDigestRender(None)

        nudge_line = f"{self._DIGEST_NUDGE}\n"
        nudge_len = len(nudge_line)

        # Split candidates: in-scope directives first (full body), then
        # everything else (pointer lines).
        directives: list[tuple[int, datetime, MemoryItem]] = []
        others: list[tuple[int, datetime, MemoryItem]] = []
        for score, updated_at, entry in candidates:
            if entry.provenance == "directive" and entry.scope == scope:
                directives.append((score, updated_at, entry))
            else:
                others.append((score, updated_at, entry))

        # Build the digest: directive full-body blocks first, then pointer
        # lines, then nudge. Track exact length.
        result_parts: list[str] = [header]
        pointer_ids: list[str] = []
        full_body_ids: list[str] = []
        used = header_len
        nudged = False

        # Phase 1: render in-scope directives as full body.
        for score, updated_at, entry in directives:
            full_block = (
                f"**Directive:** `{entry.id}` — {entry.title}"
                f"  ({entry.provenance})\n"
                f"{entry.body}\n\n"
            )
            full_len = len(full_block)
            if used + full_len <= budget:
                result_parts.append(full_block)
                if (
                    isinstance(entry.id, str) and ID_RE.fullmatch(entry.id) is not None
                    and entry.id not in full_body_ids
                ):
                    full_body_ids.append(entry.id)
                used += full_len
            else:
                # Full body doesn't fit — fall back to pointer line.
                others.append((score, updated_at, entry))

        # Apply the same ordering to pointers, including directive fallbacks.
        others.sort(key=lambda c: (c[2].title, str(c[2].id)))
        others.sort(key=lambda c: c[1], reverse=True)
        others.sort(key=lambda c: c[0], reverse=True)

        # Phase 2: pointer lines for all non-directive entries (existing logic).
        for i, (_score, _updated_at, entry) in enumerate(others):
            line = self._DIGEST_LINE_FMT.format(
                id=entry.id,
                title=entry.title,
                provenance=entry.provenance,
            ) + "\n"
            line_len = len(line)
            remaining = len(others) - i - 1

            if remaining == 0 or nudged:
                # Last item or nudge already emitted — just check line fit.
                if used + line_len <= budget:
                    result_parts.append(line)
                    if (
                        isinstance(entry.id, str) and ID_RE.fullmatch(entry.id) is not None
                        and entry.id not in pointer_ids and entry.id not in full_body_ids
                    ):
                        pointer_ids.append(entry.id)
                    used += line_len
                else:
                    break
            else:
                # More candidates follow: try to reserve for nudge.
                if used + line_len + nudge_len <= budget:
                    # Both line + future nudge fit — add line, continue.
                    result_parts.append(line)
                    if (
                        isinstance(entry.id, str) and ID_RE.fullmatch(entry.id) is not None
                        and entry.id not in pointer_ids and entry.id not in full_body_ids
                    ):
                        pointer_ids.append(entry.id)
                    used += line_len
                elif used + nudge_len <= budget:
                    # Line + nudge don't fit, but nudge alone fits — emit nudge.
                    result_parts.append(nudge_line)
                    nudged = True
                    break
                elif used + line_len <= budget:
                    # Even nudge alone doesn't fit, but the line does — add it
                    # and stop (no nudge will be emitted).
                    result_parts.append(line)
                    if (
                        isinstance(entry.id, str) and ID_RE.fullmatch(entry.id) is not None
                        and entry.id not in pointer_ids and entry.id not in full_body_ids
                    ):
                        pointer_ids.append(entry.id)
                    used += line_len
                    break
                else:
                    # Nothing fits — stop.
                    break

        # If we didn't emit a nudge but there ARE remaining items (in the
        # others group) and the last added line left room, emit nudge now.
        total_rendered = len(result_parts) - 1  # minus header
        # Count all rendered items (directive blocks + pointer lines).
        # Directives rendered as full body are already in result_parts.
        if not nudged and total_rendered < len(directives) + len(others):
            if used + nudge_len <= budget:
                result_parts.append(nudge_line)

        result = "".join(result_parts)

        # If output is header-only (no pointer lines or nudge), return None.
        if len(result_parts) <= 1:
            return MemoryDigestRender(None)

        # Final safety: result must never exceed budget.
        if len(result) > budget:
            return MemoryDigestRender(None)

        return MemoryDigestRender(result, tuple(pointer_ids), tuple(full_body_ids))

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

    # ── THR-032 P3a: explicit lifecycle transitions ──

    @command_scope()
    def set_lifecycle(
        self,
        id: str,
        lifecycle: str,
        *,
        agent: str,
        reason: str,
    ) -> tuple[MemoryItem, str]:
        """Transition a memory entry to a new lifecycle state.

        Returns ``(updated_item, prior_lifecycle)``.

        Raises:
            InvalidLearningId, LearningNotFound, InvalidLearningEntry,
            PromotedLocked
        """
        self.validate_id(id)
        if not reason or not reason.strip():
            raise InvalidLearningEntry(
                "reason_required", "reason must be non-empty"
            )
        self._content(reason)
        reason = reason.strip()
        if lifecycle not in LIFECYCLE_VALUES:
            raise InvalidLearningEntry(
                "invalid_lifecycle",
                f"lifecycle {lifecycle!r} not in {LIFECYCLE_VALUES}",
            )
        existing_path = self._find_by_id(id)
        if existing_path is None:
            raise LearningNotFound(id)
        existing = self._parse_target(existing_path.read_text())
        if existing.promoted_to is not None:
            raise PromotedLocked(id, existing.promoted_to)
        prior = existing.lifecycle
        if prior == lifecycle:
            raise InvalidLearningEntry(
                "noop_transition",
                f"lifecycle is already {lifecycle!r}",
            )
        allowed = self._ALLOWED_TRANSITIONS.get(prior, set())
        if lifecycle not in allowed:
            raise InvalidLearningEntry(
                "unsupported_transition",
                f"cannot transition from {prior!r} to {lifecycle!r}",
            )
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stamped = MemoryItem(**{**existing.__dict__})
        stamped.lifecycle = lifecycle
        stamped.lifecycle_recorded = True
        stamped.updated_by = agent
        stamped.updated_at = now
        # Write to the canonical on-disk id file (never resurrect LRN)
        self.check_proposed(stamped, replacing=existing_path)
        self._atomic_write(existing_path, self._serialize(stamped))
        return stamped, prior

    # ── THR-032 P3b: manual memory compaction ──

    def _mark_superseded_by(
        self, target_id: str, by_id: str, agent: str,
    ) -> str | None:
        """Mark an existing memory as superseded by another entry.

        Called within write_entry to maintain supersede consistency.
        Returns the prior lifecycle if a transition occurred, or None if no-op.
        """
        if not ID_RE.match(target_id):
            return None
        existing_path = self._find_by_id(target_id)
        if existing_path is None:
            return None
        existing = self._parse_target(existing_path.read_text())
        if existing.lifecycle != "valid":
            return None  # Only a still-valid predecessor can transition.
        if existing.promoted_to is not None:
            return None  # promoted items are locked
        prior = existing.lifecycle
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        stamped = MemoryItem(**{**existing.__dict__})
        stamped.lifecycle = "superseded"
        stamped.updated_by = agent
        stamped.updated_at = now
        self._atomic_write(existing_path, self._serialize(stamped))
        return prior

    # Cross-reference detection helpers for compaction protection
    def _is_referenced_by(
        self, entry_id: str, exclude_lifecycles: set[str] | None = None,
        *, ignore_supersedes: bool = False,
    ) -> bool:
        """Check non-evicted references, optionally ignoring retirement links.

        A supersedes link retires its target; it must not keep an already
        superseded target alive forever. Related/body references still protect it.
        """
        if exclude_lifecycles is None:
            exclude_lifecycles = {"evicted"}
        # Build the set of id variants to search for (MEM-NNN and LRN-NNN aliases)
        variants = set(_id_variants(entry_id))
        for path in self._entry_paths():
            try:
                entry = self._parse(path.read_text())
            except _UnreadableHistory:
                return True
            except _MissingFrontmatter:
                continue
            if entry.lifecycle in exclude_lifecycles:
                continue
            # direct refs — check all variants
            if any(v in entry.related_to for v in variants):
                return True
            if not ignore_supersedes and entry.supersedes in variants:
                return True
            # body token refs (MEM-NNN / LRN-NNN)
            for variant in variants:
                if re.search(rf"\b{re.escape(variant)}\b", entry.body):
                    return True
        return False

    def _compact_protected(
        self, entry: MemoryItem, references: _CompactionReferences | None = None,
    ) -> str | None:
        """Return a reason string if an entry is protected from auto-eviction,
        or None if it is eligible."""
        if entry.promoted_to is not None:
            return "promoted"
        if entry.provenance == "directive":
            return "directive"
        if entry.lifecycle == "evicted":
            return "already_evicted"
        if isinstance(entry, _RetainedMemoryItem):
            return "invalid_metadata"
        # A missing field already defaults to valid. Never invent a prior
        # state for an explicit null, timestamp or unknown lifecycle.
        if entry.lifecycle not in ("valid", "superseded"):
            return "invalid_lifecycle"
        if entry.scope in ("team", "org"):
            return f"scope:{entry.scope}"
        is_referenced = self._is_referenced_by if references is None else references.is_referenced
        if is_referenced(entry.id, ignore_supersedes=entry.lifecycle == "superseded"):
            return "referenced_by_others"
        return None

    def _compact_candidate(
        self,
        entry: MemoryItem,
        policy: MemoryCompactionPolicy,
        now_dt: datetime,
        *,
        references: _CompactionReferences | None = None,
    ) -> MemoryCompactionCandidate | None:
        """Evaluate a single entry for compaction eligibility.

        Returns a candidate with reason, or None if not eligible.
        """
        # Protection checks first
        protected = self._compact_protected(entry, references)
        if protected is not None:
            return None

        # Superseded beyond grace period
        if entry.lifecycle == "superseded":
            updated = _compaction_timestamp(entry.updated_at)
            if updated is not None:
                age_days = (now_dt - updated).days
                if age_days >= policy.superseded_grace_days:
                    return MemoryCompactionCandidate(
                        id=entry.id,
                        title=entry.title,
                        reason=f"superseded_{age_days}d (>={policy.superseded_grace_days}d grace)",
                        current_lifecycle="superseded",
                    )
            return None

        # Staleness uses the immutable local creation stamp, not updated_at:
        # lowering salience on an old note must not restart its stale window.
        # Missing/unusable authored_at falls back to updated_at; if neither is
        # usable, retain the entry rather than guessing an age.
        # Compute effective salience at read time (never write back).
        effective = entry.salience
        stale_since = _compaction_timestamp(entry.authored_at) or _compaction_timestamp(entry.updated_at)
        if stale_since is not None:
            age_days = max(0, (now_dt - stale_since).days)
            age_penalty = min(age_days * self._AGE_DECAY_PER_DAY, self._AGE_DECAY_CAP)
            effective -= age_penalty
            if effective <= policy.salience_floor and age_days >= policy.stale_days:
                return MemoryCompactionCandidate(
                    id=entry.id,
                    title=entry.title,
                    reason=f"stale_{age_days}d_salience_{effective}_<=_{policy.salience_floor}",
                    current_lifecycle="valid",
                )

        return None

    @command_scope()
    def compact(
        self,
        *,
        dry_run: bool,
        now: datetime | None = None,
        policy: MemoryCompactionPolicy | None = None,
        on_eviction: Callable[[MemoryCompactionResult], None] | None = None,
    ) -> MemoryCompactionResult:
        """Manual compaction dry-run or apply.

        dry_run=True: compute candidates and reasons, write nothing, return result.
        dry_run=False: re-evaluate under serialization boundary, evict eligible
        entries, regenerate index, return summary. Idempotent on rerun.
        on_eviction notifies automatic callers after each persisted eviction;
        observer failures warn and do not stop the remaining sweep.

        No hard deletes, no renumbering, no history rewrite, no automatic
        scheduling.
        """
        if policy is None:
            policy = MemoryCompactionPolicy()
        if now is None:
            now = command_time()

        # Phase 1: parse each entry once and index its reference contributions.
        # Callers serialize the whole run. Other files use this run snapshot;
        # apply refreshes each candidate and removes evicted source references.
        entries: list[tuple[Path, MemoryItem | None]] = []
        selection: _IndexReads = {}
        references = _CompactionReferences()
        for path in self._entry_paths():
            try:
                text = path.read_text(encoding="utf-8")
                entry = self._parse(text)
            except _UnreadableHistory:
                # Even a seemingly unrelated stale peer might be referenced.
                return MemoryCompactionResult(dry_run=dry_run, skipped=[
                    {"id": path.name, "reason": "parse_error"}])
            except _MissingFrontmatter:
                entries.append((path, None))
                continue
            if not dry_run:
                selection[path] = (text, entry)
            entries.append((path, entry))
            references.replace(path, entry)

        candidates: list[MemoryCompactionCandidate] = []
        candidate_paths: list[Path] = []
        skipped: list[dict] = []

        for path, entry in entries:
            if entry is None:
                skipped.append({"id": path.name, "reason": "parse_error"})
                continue

            protected = self._compact_protected(entry, references)
            if protected is not None:
                skipped.append({"id": entry.id, "reason": protected})
                continue

            cand = self._compact_candidate(entry, policy, now, references=references)
            if cand is not None:
                if len(candidates) < policy.max_evictions_per_run:
                    candidates.append(cand)
                    candidate_paths.append(path)
                else:
                    skipped.append({"id": entry.id, "reason": "cap_reached"})
            else:
                skipped.append({"id": entry.id, "reason": "not_eligible"})

        if dry_run:
            return MemoryCompactionResult(
                dry_run=True,
                candidates=candidates,
                skipped=skipped,
            )

        self.check_batch([], sequential_writes=False, _index_reads=selection)
        selection.clear()
        selected_paths = set(candidate_paths)
        self._content([entry.__dict__ for path, entry in entries
                       if path in selected_paths and entry is not None])
        # Resolve and recheck all candidates before publishing any eviction.
        # A rejected final heading must not strand an unaudited transition.
        evicted_from: dict[str, str] = {}
        errors: list[str] = []
        planned = self._plan_evictions(list(zip(candidates, candidate_paths)), references,
                                       policy, now, skipped, errors, preview=False)
        self._check_index(references.entries)
        for cand, recheck, target, stamped in planned:
            self._atomic_write(target, self._serialize(stamped))
            evicted_from[cand.id] = recheck.current_lifecycle
            # Automatic callers audit each persisted eviction before another
            # candidate or the final index can fail. Manual callers still audit
            # the full result only after compact returns.
            if on_eviction is not None:
                try:
                    on_eviction(MemoryCompactionResult(
                        dry_run=False, candidates=[recheck], evicted=[cand.id],
                        evicted_from={cand.id: recheck.current_lifecycle}))
                except Exception:
                    logging.getLogger(__name__).warning(
                        "Automatic memory compaction audit failed after eviction")

        # A failed recheck alone must leave even the index untouched.
        if planned or not errors:
            self.regenerate_index()

        return MemoryCompactionResult(
            dry_run=False,
            candidates=candidates,
            evicted=list(evicted_from),
            evicted_from=evicted_from,
            skipped=skipped,
            errors=errors,
        )

    def _plan_evictions(
        self, selected: list[tuple[MemoryCompactionCandidate, Path]], references: _CompactionReferences,
        policy: MemoryCompactionPolicy, now: datetime, skipped: list[dict], errors: list[str], *, preview: bool,
    ) -> list[tuple[MemoryCompactionCandidate, MemoryCompactionCandidate, Path, MemoryItem]]:
        """Project native lookup, candidate rechecks and reference changes in order."""
        planned = []
        staged = set()
        for cand, candidate_path in selected:
            if not ID_RE.fullmatch(cand.id):
                existing_path = None
            elif preview:
                existing_path = self._find_by_id(cand.id, destinations=references.entries)
            else:
                existing_path = self._find_by_id(cand.id)
            if existing_path is None:
                # A historical frontmatter ID need not identify its own file.
                # Keep that row in the projection unless it really disappeared.
                if not preview and not candidate_path.is_file():
                    references.discard(candidate_path)
                errors.append(f"{cand.id}: not_found_on_apply")
                skipped.append({"id": cand.id, "reason": "not_found_on_apply"})
                continue
            try:
                if preview or existing_path in staged:
                    existing = references.entries[existing_path]
                else:
                    existing = self._parse(existing_path.read_text())
            except _MissingFrontmatter:
                references.discard(existing_path)
                errors.append(f"{cand.id}: parse_error_on_apply")
                skipped.append({"id": cand.id, "reason": "parse_error_on_apply"})
                continue
            # Re-check protection and eligibility under write boundary
            references.replace(existing_path, existing)
            if existing.id != cand.id or existing_path != candidate_path:
                errors.append(f"{cand.id}: identity_mismatch_on_apply")
                skipped.append({"id": cand.id, "reason": "identity_mismatch_on_apply"})
                continue
            if self._compact_protected(existing, references) is not None:
                skipped.append({"id": cand.id, "reason": "became_protected"})
                continue
            recheck = self._compact_candidate(existing, policy, now, references=references)
            if recheck is None:
                skipped.append({"id": cand.id, "reason": "no_longer_eligible"})
                continue
            if existing.lifecycle == "evicted":
                skipped.append({"id": cand.id, "reason": "already_evicted"})
                continue
            now_str = now.strftime("%Y-%m-%dT%H:%M:%SZ")
            stamped = MemoryItem(**{**existing.__dict__})
            stamped.lifecycle = "evicted"
            stamped.updated_by = "compaction"
            stamped.updated_at = now_str
            # Preserve MEM/LRN aliases. A legacy filename mismatch can create
            # one evicted copy, never replace a sibling or repeat that transition.
            target = existing_path
            if not any(existing_path == self.path_for(mid, existing.slug) for mid in _id_variants(cand.id)):
                target = self.path_for(cand.id, existing.slug)
                if (not isinstance(existing.slug, str) or not SLUG_RE.fullmatch(existing.slug)
                        or target in references.entries or target.exists() or target.is_symlink()):
                    errors.append(f"{cand.id}: invalid_destination_on_apply")
                    skipped.append({"id": cand.id, "reason": "invalid_destination_on_apply"})
                    continue
            self._content(existing.__dict__)
            references.replace(target, stamped)
            staged.add(target)
            planned.append((cand, recheck, target, stamped))
        return planned

    # ── THR-032 P4a: improved memory search ranking ──

    # Scoring constants for P4a multi-term ranking
    _SEARCH_TITLE_EXACT = 40
    _SEARCH_TITLE_TERM = 12
    _SEARCH_TAG_TOPIC_TERM = 8
    _SEARCH_BODY_TERM = 4
    _SEARCH_BODY_CAP = 16
    _SEARCH_PROVENANCE_BOOST: dict[str, int] = {"directive": 8, "reflective": 3, "experiential": 0}
    _SEARCH_SUPERSEDED_PENALTY = 20
    _SEARCH_SALIENCE_DIVISOR = 10
    _SEARCH_SALIENCE_MAX = 10

    @staticmethod
    def _search_terms(query: str, *, stop_words: frozenset[str] = frozenset()) -> list[str]:
        """Shared whitespace tokenizer; search keeps its short-query fallback."""
        words = query.split()
        if stop_words:
            words = [word for word in words if word not in stop_words]
            query = " ".join(words)
        terms = [word for word in words if len(word) >= 3]
        return terms or ([query] if query else [])

    @classmethod
    def _term_match_score(cls, entry: MemoryItem, terms: list[str]) -> int:
        """Search's title/tag/topic/body term weights, without metadata boosts."""
        title = entry.title.lower()
        topic = entry.topic.lower()
        tags = [tag.lower() for tag in entry.tags]
        body = entry.body.lower()
        score = 0
        body_points = 0
        for term in terms:
            if term in title:
                score += cls._SEARCH_TITLE_TERM
            if term in topic or any(term in tag for tag in tags):
                score += cls._SEARCH_TAG_TOPIC_TERM
            if term in body:
                body_points += cls._SEARCH_BODY_TERM
        return score + min(body_points, cls._SEARCH_BODY_CAP)

    def search(
        self,
        query: str,
        limit: int = 20,
        include_promoted: bool = False,
        include_evicted: bool = False,
        include_superseded: bool = False,
    ) -> list[LearningSearchHit]:
        """Multi-term ranked search over memory items.

        Scoring:
        - title exact full-query substring: +40
        - title term match: +12 per term
        - tag/topic term match: +8 per term
        - body term match: +4 per term, capped at +16
        - provenance boost: directive +8, reflective +3, experiential +0
        - lifecycle penalty: superseded -20
        - effective salience: round(salience/10), max +10
        - recency tie-breaker from updated_at

        Excludes evicted and superseded by default; include with flags.
        Empty query returns no hits and exit 0.
        """
        q = query.lower().strip()
        if not q:
            return []

        terms = self._search_terms(q)

        hits: list[LearningSearchHit] = []

        for path in self._entry_paths():
            entry = self._read_index_entry(path, for_listing=True)
            if entry is None:
                continue

            # Exclusion filters
            if entry.promoted_to is not None and not include_promoted:
                continue
            if entry.lifecycle == "evicted" and not include_evicted:
                continue
            if entry.lifecycle == "superseded" and not include_superseded:
                continue

            score = self._term_match_score(entry, terms)
            if q in entry.title.lower():
                score += self._SEARCH_TITLE_EXACT

            # Metadata modifiers rank actual matches only.
            if not score:
                continue

            # Provenance boost
            score += self._SEARCH_PROVENANCE_BOOST.get(entry.provenance, 0)

            # Lifecycle penalty
            if entry.lifecycle == "superseded":
                score -= self._SEARCH_SUPERSEDED_PENALTY

            # Effective salience contribution
            salience_contrib = min(
                round(max(0, entry.salience) / self._SEARCH_SALIENCE_DIVISOR),
                self._SEARCH_SALIENCE_MAX,
            )
            score += salience_contrib

            # Snippet: prefer matching portion of body, else title
            snippet = self._snippet(entry.body, q)

            hits.append(LearningSearchHit(
                id=entry.id,
                slug=entry.slug,
                title=entry.title,
                snippet=snippet,
                score=score,
                source="memory",
                lifecycle=entry.lifecycle,
                provenance=entry.provenance,
                salience=entry.salience,
                updated_at=entry.updated_at.isoformat() if isinstance(entry.updated_at, date) else entry.updated_at,
                inherited_from=entry.inherited_from,
                imported_at=entry.imported_at,
            ))

        self.sort_search_hits(hits)
        return hits[:limit]

    @staticmethod
    def sort_search_hits(hits: list[LearningSearchHit]) -> None:
        """Use the same stable ranking before truncation and after KB federation."""
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        hits.sort(key=lambda hit: (hit.title, str(hit.id)))
        hits.sort(key=lambda hit: _compaction_timestamp(hit.updated_at) or oldest, reverse=True)
        hits.sort(key=lambda hit: (hit.score, hit.salience or 0), reverse=True)


# Back-compat aliases (THR-032 Phase 1). The class + dataclass are renamed to
# MemoryStore / MemoryItem; these aliases keep all current importers
# (workspace_adapters.py, dreams.py, agents.py, tests) resolving the pre-rename
# names with zero signature change. Retired in a later cleanup, not in Phase 1.
LearningsStore = MemoryStore
LearningEntry = MemoryItem
