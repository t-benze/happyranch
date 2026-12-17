"""Local timestamp policy for memory and KB frontmatter."""

import re

import yaml


class NoteLoader(yaml.SafeLoader):
    """Keep quoted strings verbatim and render native timestamps at any depth."""


def _timestamp(loader, node):
    return loader.construct_yaml_timestamp(node).isoformat()


NoteLoader.add_constructor("tag:yaml.org,2002:timestamp", _timestamp)


def split_kb_header(text: str) -> tuple[str, str]:
    """Only unindented, standalone fence lines delimit KB frontmatter."""
    parts = re.split(r"^---[ \t]*\r?$", text, maxsplit=2, flags=re.MULTILINE)
    if parts[0]:
        raise ValueError("missing frontmatter")
    if len(parts) < 3:
        raise ValueError("missing closing '---' fence")
    return parts[1], parts[2].lstrip("\n")
