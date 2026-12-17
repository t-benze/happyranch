"""Read-only inputs to KB cleanup. Never migrate memory or regenerate projections."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import fields
from datetime import date
from difflib import SequenceMatcher
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import unquote

import yaml

from runtime.infrastructure.kb_store import KBEntry, KBStore, SLUG_RE
from runtime.infrastructure.learnings_store import MemoryStore


def canonical(data: object) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(data: object) -> str:
    return sha256(canonical(data).encode()).hexdigest()


def children(directory: Path) -> list[Path]:
    if directory.is_symlink():
        raise ValueError("unsafe directory")
    try:
        return sorted(directory.iterdir())
    except FileNotFoundError:
        return []


def read_bytes(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("unsafe entry")
    return path.read_bytes()


def promoted(root: Path) -> set[str]:
    targets = set()
    for workspace in children(root / "workspaces"):
        if workspace.is_symlink():
            raise ValueError("unsafe workspace")
        if not workspace.is_dir():
            continue
        for name in ("memory", "learnings"):
            store = MemoryStore(workspace / name)
            for path in children(store.root):
                if path.name.startswith(("MEM-", "LRN-")) and path.suffix == ".md":
                    item, _ = store.parse_revision(read_bytes(path))
                    if item.promoted_to is not None:
                        # Historical writes used $ with match(), accepting one final LF.
                        # Keep that exact key, never trim it into a different entry.
                        if not isinstance(item.promoted_to, str) or not SLUG_RE.match(item.promoted_to):
                            raise ValueError("invalid promoted pointer")
                        targets.add(item.promoted_to)
    return targets


def inventory(store: KBStore) -> tuple[dict[str, bytes], dict[str, str]]:
    active = {}
    archives = {}
    for path in children(store.root):
        if path.suffix == ".md" and path.name != "_index.md":
            active[path.stem] = read_bytes(path)
    for folder in children(store.root / ".retired"):
        for path in children(folder):
            if path.name == "manifest.json" or path.suffix == ".md":
                archives[f"{folder.name}/{path.name}"] = sha256(read_bytes(path)).hexdigest()
    return active, archives


# KB paths, Markdown relative links, explicit CLI references and wiki links.
_LINK = re.compile(
    r"(?:\bkb(?:://|[/:])|\bkb\s+get\s+(?:--org(?:=|\s+)\S+\s+)?(?:--\s+)?['\"]?"
    r"|\[\[(?!kb[:/])|See KB precedent: `)"
    r"([a-z0-9][a-z0-9-]{0,63})(?![a-z0-9-])"
)


# Definitions can sit inside quotes and list items. Decode destinations only,
# leaving ordinary prose and CLI arguments untouched.
_CONTAINER = r"[ \t]*(?:(?:>|[-+*]|[0-9]{1,9}[.)])[ \t]*)*"
_DESTINATION = re.compile(
    rf"(?:\]\(|^{_CONTAINER}\[[^\]\n]+\]:)[ \t]*(?:\r?\n{_CONTAINER})?<?([^\s)>?#]+)", re.M
)
_ENTRY_PATH = re.compile(r"(?:\./)?(?:kb(?:://|[/:]))?([a-z0-9][a-z0-9-]{0,63})(?:\.md)?")


def actionable(slug: str) -> bool:
    # These literal GET routes take precedence over the entry route.
    return slug not in ("search", "stats") and SLUG_RE.fullmatch(slug) is not None


_HEADER_FIELDS = {field.name for field in fields(KBEntry)} - {"body"}


def _is_kb_header(block: str) -> bool:
    # Horizontal rules can also delimit ordinary Markdown. Only ignore a
    # recognizable KB header, never an arbitrary YAML scalar or mapping.
    try:
        header = yaml.safe_load(block)
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError):
        return False
    return (isinstance(header, dict) and isinstance(header.get("title"), str)
            and bool(header["title"].strip()) and header.keys() <= _HEADER_FIELDS)


def fingerprint(entry: KBEntry) -> tuple[str, str]:
    text = entry.body.strip()
    if text.startswith("---"):
        parts = re.split(r"(?m)^---[ \t]*\r?$", text, maxsplit=2)
        if len(parts) == 3 and not parts[0] and _is_kb_header(parts[1]):
            text = parts[2].strip()
    return entry.topic, text


def analyze(entries: dict[str, KBEntry], pointers: set[str], today: date) -> dict:
    protected = set(pointers)
    flags: dict[str, set[str]] = {"stale": set(), "dead_reference": set(), "near_title": set()}
    groups = defaultdict(list)
    successors = defaultdict(list)
    titles = {}
    for slug, entry in entries.items():
        if (entry.type.casefold() in {"ruling", "adr"} or (entry.authored_by or "").casefold() == "founder"
                or not actionable(slug)):
            protected.add(slug)
        related = entry.related_entries
        if isinstance(related, str):
            related = [related]
        if not isinstance(related, list) or not all(isinstance(t, str) for t in related):
            raise ValueError("invalid KB references")
        destinations = (unquote(url) for url in _DESTINATION.findall(entry.body))
        links = [match[1] for url in destinations if (match := _ENTRY_PATH.fullmatch(url))]
        for target in [*related, *_LINK.findall(entry.body), *links]:
            if target not in entries:
                flags["dead_reference"].add(slug)
            elif target != slug:
                protected.add(target)
        if entry.supersedes:
            if entry.supersedes not in entries:
                flags["dead_reference"].add(slug)
            elif actionable(slug) and actionable(entry.supersedes):
                successors[entry.supersedes].append(slug)
        try:
            stamp = date.fromisoformat(str(entry.updated_at or entry.authored_at)[:10])
            if (today - stamp).days > 90:
                flags["stale"].add(slug)
        except ValueError:
            pass
        key = fingerprint(entry)
        if key[1] and actionable(slug):
            groups[key].append(slug)
        title = entry.title.lower().strip()
        matcher = SequenceMatcher(None, "", title)
        for other, earlier in titles.items():
            matcher.set_seq1(earlier)
            if matcher.real_quick_ratio() >= .7 and matcher.quick_ratio() >= .7 and matcher.ratio() >= .7:
                flags["near_title"].update((other, slug))
        titles[slug] = title

    proposed = {}
    for source, targets in successors.items():
        if len(targets) == 1 and source != targets[0]:
            proposed[source] = dict(slug=source, survivor_slug=targets[0], reason="superseded",
                                    evidence="Explicit supersedes")
    for members in groups.values():
        # Existing entries precede the import, whose insertion order is candidate ID.
        survivor = next((s for s in members if s not in proposed), None)
        if survivor:
            for slug in members:
                if slug != survivor and slug not in proposed:
                    proposed[slug] = dict(slug=slug, survivor_slug=survivor, reason="duplicate")
    # Ambiguous chains and cycles need manager resolution, never an automatic fold.
    actions = [row for row in proposed.values() if row["survivor_slug"] not in proposed]
    return dict(proposed=actions, protected=sorted(protected.intersection(entries)),
                flags={k: sorted(v) for k, v in flags.items()})
