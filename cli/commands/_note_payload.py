"""Loss checks shared by memory YAML and KB Markdown headers."""

import json

import yaml

from runtime.infrastructure.note_yaml import NoteLoader


HELP = ('Quote timestamps and values containing " #" at any depth. '
        'Use title: "Fix #123". Plain title: Fix #123 and timestamps that change spelling are rejected.')


class _PayloadLoader(NoteLoader):
    def compose_scalar_node(self, anchor):
        # Resolution normally discards the distinction between an implicit
        # timestamp and a deliberate !!timestamp conversion.
        tagged = self.peek_event().tag is not None
        node = super().compose_scalar_node(anchor)
        node.explicit_tag = tagged
        return node


def read_note_yaml(raw: str):
    loader = _PayloadLoader(raw)
    seen = set()

    def check(node, field):
        if node in seen:
            return  # An alias shares its anchor's marks, including in cycles.
        seen.add(node)
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                name = str(key.value) if isinstance(key, yaml.ScalarNode) else "?"
                child = f"{field}.{name}" if field else name
                if key.tag != "tag:yaml.org,2002:merge":
                    check(key, child)
                check(value, child)
        elif isinstance(node, yaml.SequenceNode):
            for item in node.value:
                check(item, field)
        elif node.style is None:
            # A node can start at an anchor on a preceding line. Check the
            # scalar end and resolved (possibly folded) text independently.
            # Absolute indices include the BOM. Only skip horizontal padding
            # on the scalar's own line, even when its key is on another line.
            end = node.end_mark.index
            while end < len(raw) and raw[end] in " \t":
                end += 1
            if raw.startswith("#", end):
                raise ValueError(f"field '{field}' loses a YAML comment, quote the entire value")
            if not node.explicit_tag and node.value:
                try:
                    value = loader.construct_object(node)
                    spelling = value if isinstance(value, str) else json.dumps(value, allow_nan=False)
                except (ValueError, OverflowError):
                    spelling = None
                if spelling != node.value:
                    raise ValueError(f"field '{field}' changes spelling in YAML, quote the value")

    try:
        root = loader.get_single_node()
        if root is None:
            return None
        check(root, "")
        return loader.construct_document(root)
    except yaml.YAMLError:
        raise ValueError("invalid YAML payload") from None
    finally:
        loader.dispose()
