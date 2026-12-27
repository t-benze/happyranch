"""Process-local input for Linux source startup, set before importing config."""
from __future__ import annotations

# None keeps ordinary file loading. An absent file in a checked source
# launch is pinned as empty bytes so it cannot appear on a later Settings().
source_yaml: bytes | None = None
