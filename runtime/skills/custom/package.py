"""Bounded text packages stored in one immutable custom-skill artifact.

Single-file artifacts remain the original UTF-8 SKILL.md bytes. Multi-file
artifacts use canonical JSON; content_hash always hashes the artifact bytes.
No archive extraction, external member paths or filesystem objects are accepted.
"""
from __future__ import annotations

import hashlib
import json
import re

FILE_BYTES = 64 * 1024
PACKAGE_BYTES = 256 * 1024
REFERENCE_COUNT = 20
FORMAT = "happyranch-custom-skill/1"
_PATH = re.compile(r"references/[A-Za-z0-9][A-Za-z0-9._-]*\.(?:md|txt)", re.ASCII)


class PackageError(ValueError):
    """Invalid package transport, member or budget."""


def _text_bytes(value: object) -> bytes:
    if not isinstance(value, str):
        raise PackageError("File content must be UTF-8 text")
    try:
        data = value.encode("utf-8")
    except UnicodeError as exc:
        raise PackageError("File content must be UTF-8 text") from exc
    if any((ord(char) < 32 and char not in "\t\n\r") or 127 <= ord(char) <= 159 for char in value):
        raise PackageError("File content contains NUL or binary control bytes")
    if len(data) > FILE_BYTES:
        raise PackageError("Each file is limited to 65536 UTF-8 bytes")
    return data


def reference_files(skill_md: str, references: object = None) -> dict[str, str]:
    """Validate a complete snapshot; ordered records preserve duplicate names."""
    total = len(_text_bytes(skill_md))
    if references is None:
        references = []
    if not isinstance(references, list) or len(references) > REFERENCE_COUNT:
        raise PackageError("references must be a list of at most 20 text files")
    result: dict[str, str] = {}
    seen: set[str] = set()
    for item in references:
        if not isinstance(item, dict) or set(item) != {"path", "content"}:
            raise PackageError("Each reference must contain only path and content")
        path = item["path"]
        if not isinstance(path, str) or len(path) > 200 or not _PATH.fullmatch(path):
            raise PackageError("Use flat references/<name>.md or .txt paths (ASCII, no hidden files)")
        if path.casefold() in seen:
            raise PackageError("Duplicate or case-colliding reference path")
        seen.add(path.casefold())
        total += len(_text_bytes(item["content"]))
        result[path] = item["content"]
    if total > PACKAGE_BYTES:
        raise PackageError("The whole package is limited to 262144 UTF-8 content bytes")
    return dict(sorted(result.items()))


def encode_package(skill_md: str, references: dict[str, str] | None = None) -> bytes:
    """Stable package identity; legacy single-file hash/key remain unchanged."""
    if not references:
        return skill_md.encode("utf-8")
    return json.dumps(
        {"format": FORMAT, "skill_md": skill_md, "references": references},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")


def package_hash(skill_md: str, references: dict[str, str] | None = None) -> str:
    return hashlib.sha256(encode_package(skill_md, references)).hexdigest()


def decode_package(content: bytes, artifact_key: str) -> dict[str, bytes]:
    """Decode verified artifact bytes without interpreting SKILL.md as JSON.

    Historical single-file bodies are never revalidated under new limits.
    Multi-file bodies must be canonical and satisfy the package contract.
    """
    if artifact_key.endswith("/SKILL.md"):
        return {"SKILL.md": content}
    if not artifact_key.endswith("/package.json"):
        raise PackageError("Unknown custom-skill artifact format")
    try:
        package = json.loads(content.decode("utf-8"))
        if set(package) != {"format", "skill_md", "references"} or package["format"] != FORMAT:
            raise PackageError("Unknown custom-skill package format")
        raw_refs = package["references"]
        if not isinstance(raw_refs, dict) or not raw_refs:
            raise PackageError("Package artifact requires reference files")
        refs = reference_files(package["skill_md"], [
            {"path": path, "content": text} for path, text in raw_refs.items()
        ])
        if encode_package(package["skill_md"], refs) != content:
            raise PackageError("Noncanonical custom-skill artifact")
        return {"SKILL.md": package["skill_md"].encode("utf-8"),
                **{path: text.encode("utf-8") for path, text in refs.items()}}
    except (UnicodeError, ValueError, TypeError, KeyError) as exc:
        raise PackageError("Invalid custom-skill package artifact") from exc
