"""Local timestamp policy for memory and KB frontmatter."""

import yaml


class NoteLoader(yaml.SafeLoader):
    """Keep quoted strings verbatim and render native timestamps at any depth."""


def _timestamp(loader, node):
    return loader.construct_yaml_timestamp(node).isoformat()


NoteLoader.add_constructor("tag:yaml.org,2002:timestamp", _timestamp)
