"""Local timestamp policy for memory and KB frontmatter."""

import re

import yaml


class NoteLoader(yaml.SafeLoader):
    """Keep quoted strings verbatim and render native timestamps at any depth."""


def _timestamp(loader, node):
    return loader.construct_yaml_timestamp(node).isoformat()


NoteLoader.add_constructor("tag:yaml.org,2002:timestamp", _timestamp)


def split_note_header(text: str) -> tuple[str, str]:
    """Accept a YAML comment on the opening line and only a standalone closing fence."""
    opening = re.match(r"^---(?:[ \t]+#[^\r\n]*)?[ \t]*\r?$", text, flags=re.MULTILINE)
    if not opening:
        raise ValueError("missing frontmatter")
    parts = re.split(r"^---[ \t]*\r?$", text[opening.end():], maxsplit=1, flags=re.MULTILINE)
    if len(parts) != 2:
        raise ValueError("missing closing '---' fence")
    return parts[0], parts[1].lstrip("\n")
